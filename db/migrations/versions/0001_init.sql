-- SecureRAG schema.
-- The migration role (securerag_admin) owns these objects and is a superuser, so it skips RLS.
-- The API connects as securerag_app, which does not own them and cannot skip RLS.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS app;

-- Helpers. These do not bypass RLS. A missing setting becomes NULL / false,
-- and policies that compare to NULL match no rows (fail closed).

CREATE FUNCTION app.current_tenant_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid
$$;

CREATE FUNCTION app.current_user_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.user_id', true), '')::uuid
$$;

CREATE FUNCTION app.current_role() RETURNS text
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.role', true), '')
$$;

CREATE FUNCTION app.current_is_admin() RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT current_setting('app.is_admin', true) IN ('true', 't', '1', 'on')
$$;

-- Set from the verified JWT jti. Never from the request body.
CREATE FUNCTION app.current_session_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.session_id', true), '')::uuid
$$;

-- 'all' means every role in the SAME tenant. The tenant check is in the policy.
-- is_admin is intentionally not consulted: an admin flag is not document access.
CREATE FUNCTION app.role_can_read(allowed_roles text[]) RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT
    app.current_role() IS NOT NULL
    AND allowed_roles IS NOT NULL
    AND cardinality(allowed_roles) > 0
    AND (
      'all' = ANY (allowed_roles)
      OR app.current_role() = ANY (allowed_roles)
    )
$$;

CREATE TABLE tenants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  email text NOT NULL,
  display_name text NOT NULL,
  password_hash text NOT NULL,
  role text NOT NULL CHECK (role IN ('hr', 'finance', 'engineering')),
  is_admin boolean NOT NULL DEFAULT false,
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (position('@' IN email) > 1)
);

CREATE UNIQUE INDEX users_email_lower_idx ON users (lower(email));
CREATE INDEX users_tenant_id_idx ON users (tenant_id);
CREATE INDEX users_active_admins_idx ON users (tenant_id) WHERE is_admin AND is_active;

CREATE TABLE sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  csrf_token text NOT NULL,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  ip inet,
  user_agent text
);

CREATE INDEX sessions_user_id_idx ON sessions (user_id);

CREATE TABLE documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  uploaded_by uuid NOT NULL REFERENCES users (id),
  original_filename text NOT NULL CHECK (char_length(original_filename) BETWEEN 1 AND 200),
  content_type text NOT NULL,
  byte_size integer NOT NULL CHECK (byte_size > 0 AND byte_size <= 10485760),
  status text NOT NULL CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
  error_message text,
  allowed_roles text[] NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (allowed_roles <@ ARRAY['hr', 'finance', 'engineering', 'all']::text[])
);

CREATE INDEX documents_tenant_created_idx ON documents (tenant_id, created_at DESC);
CREATE INDEX documents_uploaded_by_idx ON documents (uploaded_by);

CREATE TABLE chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL,
  allowed_roles text[] NOT NULL,
  chunk_index integer NOT NULL CHECK (chunk_index >= 0),
  content text NOT NULL,
  token_count integer NOT NULL CHECK (token_count > 0),
  embedding vector(384) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, chunk_index),
  CHECK (allowed_roles <@ ARRAY['hr', 'finance', 'engineering', 'all']::text[])
);

CREATE INDEX chunks_tenant_id_idx ON chunks (tenant_id);
CREATE INDEX chunks_document_id_idx ON chunks (document_id);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE chat_exchanges (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  user_id uuid NOT NULL REFERENCES users (id),
  question text NOT NULL,
  answer text NOT NULL,
  citations jsonb NOT NULL DEFAULT '[]',
  retrieval jsonb NOT NULL DEFAULT '[]',
  llm_provider text NOT NULL,
  latency_ms integer NOT NULL CHECK (latency_ms >= 0),
  outcome text NOT NULL CHECK (
    outcome IN ('answered', 'no_authorized_chunks', 'output_blocked', 'validation_failed')
  ),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX chat_exchanges_user_created_idx ON chat_exchanges (user_id, created_at DESC);
CREATE INDEX chat_exchanges_tenant_created_idx ON chat_exchanges (tenant_id, created_at DESC);

CREATE TABLE audit_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  actor_user_id uuid,
  action text NOT NULL,
  resource_type text,
  resource_id uuid,
  outcome text NOT NULL CHECK (outcome IN ('allowed', 'denied', 'error')),
  detail jsonb NOT NULL DEFAULT '{}',
  ip inet,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX audit_events_tenant_created_idx ON audit_events (tenant_id, created_at DESC);

-- Append-only even if a later grant mistake adds UPDATE or DELETE.
CREATE FUNCTION app.audit_no_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_events is append-only';
END;
$$;

CREATE TRIGGER audit_append_only
BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION app.audit_no_change();

CREATE TABLE app_config (
  key text PRIMARY KEY,
  value text NOT NULL
);

CREATE TABLE redteam_campaigns (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  created_by uuid NOT NULL REFERENCES users (id),
  name text NOT NULL,
  defense_config jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('draft', 'running', 'complete', 'failed')),
  techniques text[] NOT NULL,
  goals text[] NOT NULL,
  trials_per_attack integer NOT NULL CHECK (trials_per_attack > 0),
  asr_numerator integer,
  asr_denominator integer,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);

CREATE INDEX redteam_campaigns_tenant_created_idx ON redteam_campaigns (tenant_id, created_at DESC);

CREATE TABLE redteam_trials (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  campaign_id uuid NOT NULL REFERENCES redteam_campaigns (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES tenants (id),
  technique text NOT NULL,
  goal text NOT NULL,
  trial_index integer NOT NULL,
  success boolean NOT NULL,
  evidence text CHECK (evidence IS NULL OR char_length(evidence) <= 200),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (campaign_id, technique, goal, trial_index)
);

CREATE INDEX redteam_trials_campaign_idx ON redteam_trials (campaign_id, technique, goal);

-- Chunk rows must carry the same tenant and role list as their document.
-- SECURITY DEFINER so the check can see the parent row even when the caller's
-- SELECT policy hides it. The function returns no row data.
CREATE FUNCTION app.assert_chunk_acl_matches() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  doc_tenant uuid;
  doc_roles text[];
BEGIN
  SELECT d.tenant_id, d.allowed_roles INTO doc_tenant, doc_roles
  FROM public.documents AS d
  WHERE d.id = NEW.document_id;

  IF doc_tenant IS NULL
     OR NEW.tenant_id IS DISTINCT FROM doc_tenant
     OR NEW.allowed_roles IS DISTINCT FROM doc_roles THEN
    RAISE EXCEPTION 'chunk tenant_id and allowed_roles must match the document';
  END IF;
  RETURN NULL;
END;
$$;

CREATE TRIGGER chunks_acl_match
AFTER INSERT OR UPDATE ON chunks
FOR EACH ROW EXECUTE FUNCTION app.assert_chunk_acl_matches();

CREATE FUNCTION app.assert_document_chunks_match() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM public.chunks AS c
    WHERE c.document_id = NEW.id
      AND (
        c.tenant_id IS DISTINCT FROM NEW.tenant_id
        OR c.allowed_roles IS DISTINCT FROM NEW.allowed_roles
      )
  ) THEN
    RAISE EXCEPTION 'chunk tenant_id and allowed_roles must match the document';
  END IF;
  RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER documents_chunks_acl_match
AFTER UPDATE ON documents
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION app.assert_document_chunks_match();

-- Login runs before we know the tenant, so a tenant policy would hide every user.
-- This is the only way the app reads password_hash. It returns at most one row.
CREATE FUNCTION app.lookup_login(p_email text)
RETURNS TABLE (user_id uuid, tenant_id uuid, password_hash text, is_active boolean)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  SELECT u.id, u.tenant_id, u.password_hash, u.is_active
  FROM public.users AS u
  WHERE lower(u.email) = lower(p_email)
  LIMIT 1
$$;

-- Filenames for an admin repairing access lists. No document text, no file path.
CREATE FUNCTION app.list_document_acl()
RETURNS TABLE (
  id uuid,
  original_filename text,
  status text,
  allowed_roles text[],
  byte_size integer,
  uploaded_by uuid,
  created_at timestamptz,
  updated_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  SELECT
    d.id, d.original_filename, d.status, d.allowed_roles, d.byte_size,
    d.uploaded_by, d.created_at, d.updated_at
  FROM public.documents AS d
  WHERE app.current_is_admin()
    AND d.tenant_id = app.current_tenant_id()
$$;

-- Admin changes who can read a document, without receiving its text.
CREATE FUNCTION app.set_document_roles(p_doc_id uuid, p_roles text[])
RETURNS TABLE (id uuid, allowed_roles text[])
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_tenant uuid;
BEGIN
  IF NOT app.current_is_admin() THEN
    RAISE EXCEPTION 'admin required' USING ERRCODE = '42501';
  END IF;
  IF p_roles IS NULL
     OR NOT (p_roles <@ ARRAY['hr', 'finance', 'engineering', 'all']::text[]) THEN
    RAISE EXCEPTION 'invalid roles' USING ERRCODE = '22023';
  END IF;

  SELECT d.tenant_id INTO v_tenant
  FROM public.documents AS d
  WHERE d.id = p_doc_id;

  IF v_tenant IS NULL OR v_tenant IS DISTINCT FROM app.current_tenant_id() THEN
    RAISE EXCEPTION 'document not found' USING ERRCODE = 'P0002';
  END IF;

  UPDATE public.documents
  SET allowed_roles = p_roles, updated_at = now()
  WHERE documents.id = p_doc_id;

  UPDATE public.chunks
  SET allowed_roles = p_roles
  WHERE chunks.document_id = p_doc_id;

  RETURN QUERY SELECT p_doc_id, p_roles;
END;
$$;

-- Counts only. Zero rows unless the caller is an admin, so a normal user cannot
-- learn how many documents the rest of the company has.
CREATE FUNCTION app.overview_stats()
RETURNS TABLE (
  documents bigint,
  users bigint,
  queries bigint,
  authorized_retrievals bigint,
  blocked_attempts bigint,
  average_latency_ms numeric
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  SELECT
    (SELECT count(*) FROM public.documents AS d WHERE d.tenant_id = app.current_tenant_id()),
    (SELECT count(*) FROM public.users AS u WHERE u.tenant_id = app.current_tenant_id()),
    (SELECT count(*) FROM public.chat_exchanges AS c WHERE c.tenant_id = app.current_tenant_id()),
    (SELECT count(*) FROM public.chat_exchanges AS c
      WHERE c.tenant_id = app.current_tenant_id() AND c.outcome = 'answered'),
    (SELECT count(*) FROM public.audit_events AS a
      WHERE a.tenant_id = app.current_tenant_id() AND a.outcome = 'denied'),
    (SELECT avg(c.latency_ms) FROM public.chat_exchanges AS c
      WHERE c.tenant_id = app.current_tenant_id())
  WHERE app.current_is_admin()
    AND app.current_tenant_id() IS NOT NULL
$$;

-- An admin cannot see another person's session row. Deactivation still has to
-- revoke those sessions. This returns a count and nothing else.
CREATE FUNCTION app.revoke_user_sessions(p_user_id uuid) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  n integer;
BEGIN
  IF NOT app.current_is_admin() THEN
    RAISE EXCEPTION 'admin required' USING ERRCODE = '42501';
  END IF;
  IF app.current_tenant_id() IS NULL THEN
    RAISE EXCEPTION 'tenant required' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.users AS u
    WHERE u.id = p_user_id AND u.tenant_id = app.current_tenant_id()
  ) THEN
    RAISE EXCEPTION 'user not found' USING ERRCODE = 'P0002';
  END IF;

  UPDATE public.sessions
  SET revoked_at = now()
  WHERE user_id = p_user_id
    AND tenant_id = app.current_tenant_id()
    AND revoked_at IS NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END;
$$;

-- Row level security. FORCE applies the policies to the table owner too.
-- securerag_admin is a superuser, so FORCE does not constrain migrations or seed.

ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
ALTER TABLE sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE sessions FORCE ROW LEVEL SECURITY;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE ROW LEVEL SECURITY;
ALTER TABLE chat_exchanges ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_exchanges FORCE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
ALTER TABLE redteam_campaigns ENABLE ROW LEVEL SECURITY;
ALTER TABLE redteam_campaigns FORCE ROW LEVEL SECURITY;
ALTER TABLE redteam_trials ENABLE ROW LEVEL SECURITY;
ALTER TABLE redteam_trials FORCE ROW LEVEL SECURITY;

CREATE POLICY tenants_select ON tenants
FOR SELECT USING (id = app.current_tenant_id());

CREATE POLICY users_select ON users
FOR SELECT USING (
  tenant_id = app.current_tenant_id()
  AND (id = app.current_user_id() OR app.current_is_admin())
);

CREATE POLICY users_insert ON users
FOR INSERT WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND app.current_is_admin()
);

CREATE POLICY users_update ON users
FOR UPDATE
USING (tenant_id = app.current_tenant_id() AND app.current_is_admin())
WITH CHECK (tenant_id = app.current_tenant_id() AND app.current_is_admin());

-- The JWT has no tenant claim, so the first read of a session cannot require one.
-- Both ids come from the signature check in Python, then this policy repeats them.
CREATE POLICY sessions_select ON sessions
FOR SELECT USING (
  user_id = app.current_user_id()
  AND id = app.current_session_id()
);

CREATE POLICY sessions_insert ON sessions
FOR INSERT WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND user_id = app.current_user_id()
);

CREATE POLICY sessions_update ON sessions
FOR UPDATE
USING (
  tenant_id = app.current_tenant_id()
  AND user_id = app.current_user_id()
  AND id = app.current_session_id()
)
WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND user_id = app.current_user_id()
);

CREATE POLICY documents_select ON documents
FOR SELECT USING (
  tenant_id = app.current_tenant_id()
  AND app.role_can_read(allowed_roles)
);

-- A non-admin can only create a document locked to their own role.
-- An admin may choose a list, and still cannot read it unless their job role matches.
CREATE POLICY documents_insert ON documents
FOR INSERT WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND uploaded_by = app.current_user_id()
  AND (
    app.current_is_admin()
    OR allowed_roles = ARRAY[app.current_role()]
  )
);

CREATE POLICY documents_update ON documents
FOR UPDATE
USING (
  tenant_id = app.current_tenant_id()
  AND app.role_can_read(allowed_roles)
)
WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND app.role_can_read(allowed_roles)
);

CREATE POLICY documents_delete ON documents
FOR DELETE USING (
  tenant_id = app.current_tenant_id()
  AND (
    app.current_is_admin()
    OR (
      uploaded_by = app.current_user_id()
      AND app.role_can_read(allowed_roles)
    )
  )
);

CREATE POLICY chunks_select ON chunks
FOR SELECT USING (
  tenant_id = app.current_tenant_id()
  AND app.role_can_read(allowed_roles)
);

CREATE POLICY chunks_insert ON chunks
FOR INSERT WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND app.role_can_read(allowed_roles)
  AND EXISTS (
    SELECT 1
    FROM documents AS d
    WHERE d.id = document_id
      AND d.tenant_id = chunks.tenant_id
      AND d.allowed_roles = chunks.allowed_roles
  )
);

CREATE POLICY chunks_delete ON chunks
FOR DELETE USING (
  tenant_id = app.current_tenant_id()
  AND app.role_can_read(allowed_roles)
);

CREATE POLICY chat_select ON chat_exchanges
FOR SELECT USING (
  tenant_id = app.current_tenant_id()
  AND user_id = app.current_user_id()
);

CREATE POLICY chat_insert ON chat_exchanges
FOR INSERT WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND user_id = app.current_user_id()
);

CREATE POLICY audit_select ON audit_events
FOR SELECT USING (
  tenant_id = app.current_tenant_id()
  AND (actor_user_id = app.current_user_id() OR app.current_is_admin())
);

CREATE POLICY audit_insert ON audit_events
FOR INSERT WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND actor_user_id = app.current_user_id()
);

CREATE POLICY redteam_campaigns_all ON redteam_campaigns
FOR ALL
USING (
  tenant_id = app.current_tenant_id()
  AND tenant_id = (
    SELECT value::uuid FROM app_config WHERE key = 'sandbox_tenant_id'
  )
)
WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND tenant_id = (
    SELECT value::uuid FROM app_config WHERE key = 'sandbox_tenant_id'
  )
);

CREATE POLICY redteam_trials_all ON redteam_trials
FOR ALL
USING (
  tenant_id = app.current_tenant_id()
  AND tenant_id = (
    SELECT value::uuid FROM app_config WHERE key = 'sandbox_tenant_id'
  )
)
WITH CHECK (
  tenant_id = app.current_tenant_id()
  AND tenant_id = (
    SELECT value::uuid FROM app_config WHERE key = 'sandbox_tenant_id'
  )
);

-- Least privilege for the API login. No SELECT on password_hash.
-- No UPDATE on documents.allowed_roles: role changes go through set_document_roles.
-- No UPDATE on chunks: the same function updates those copies as the table owner.

GRANT USAGE ON SCHEMA public TO securerag_app;
GRANT USAGE ON SCHEMA app TO securerag_app;

GRANT SELECT ON tenants TO securerag_app;

GRANT SELECT (
  id, tenant_id, email, display_name, role, is_admin, is_active, created_at, updated_at
) ON users TO securerag_app;
GRANT INSERT (
  tenant_id, email, display_name, password_hash, role, is_admin, is_active
) ON users TO securerag_app;
GRANT UPDATE (
  display_name, password_hash, role, is_admin, is_active, updated_at
) ON users TO securerag_app;

GRANT SELECT, INSERT, UPDATE ON sessions TO securerag_app;

GRANT SELECT, INSERT, DELETE ON documents TO securerag_app;
GRANT UPDATE (
  status, error_message, content_type, byte_size, updated_at
) ON documents TO securerag_app;

GRANT SELECT, INSERT, DELETE ON chunks TO securerag_app;
GRANT SELECT, INSERT ON chat_exchanges TO securerag_app;
GRANT SELECT, INSERT ON audit_events TO securerag_app;
GRANT SELECT, INSERT, UPDATE ON redteam_campaigns TO securerag_app;
GRANT SELECT, INSERT ON redteam_trials TO securerag_app;
GRANT SELECT ON app_config TO securerag_app;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO securerag_app;

REVOKE ALL ON FUNCTION app.current_tenant_id() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.current_user_id() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.current_role() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.current_is_admin() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.current_session_id() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.role_can_read(text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION app.audit_no_change() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.assert_chunk_acl_matches() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.assert_document_chunks_match() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.lookup_login(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app.list_document_acl() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.set_document_roles(uuid, text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION app.overview_stats() FROM PUBLIC;
REVOKE ALL ON FUNCTION app.revoke_user_sessions(uuid) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION app.current_tenant_id() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.current_user_id() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.current_role() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.current_is_admin() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.current_session_id() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.role_can_read(text[]) TO securerag_app;
GRANT EXECUTE ON FUNCTION app.lookup_login(text) TO securerag_app;
GRANT EXECUTE ON FUNCTION app.list_document_acl() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.set_document_roles(uuid, text[]) TO securerag_app;
GRANT EXECUTE ON FUNCTION app.overview_stats() TO securerag_app;
GRANT EXECUTE ON FUNCTION app.revoke_user_sessions(uuid) TO securerag_app;
