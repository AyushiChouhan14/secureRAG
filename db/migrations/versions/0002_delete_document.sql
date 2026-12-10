-- Postgres also applies the SELECT policy to DELETE. The admin branch of
-- documents_delete never sees a row the admin's job role cannot read.
-- This function enforces the same rule and returns only the id, never text.

CREATE FUNCTION app.delete_document(p_doc_id uuid) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_tenant uuid;
  v_uploader uuid;
  v_roles text[];
BEGIN
  SELECT d.tenant_id, d.uploaded_by, d.allowed_roles
    INTO v_tenant, v_uploader, v_roles
  FROM public.documents AS d
  WHERE d.id = p_doc_id;

  IF v_tenant IS NULL OR v_tenant IS DISTINCT FROM app.current_tenant_id() THEN
    RAISE EXCEPTION 'document not found' USING ERRCODE = 'P0002';
  END IF;

  IF NOT (
    app.current_is_admin()
    OR (
      v_uploader = app.current_user_id()
      AND app.role_can_read(v_roles)
    )
  ) THEN
    -- Same error as a missing id, so the caller cannot learn that the row exists.
    RAISE EXCEPTION 'document not found' USING ERRCODE = 'P0002';
  END IF;

  DELETE FROM public.documents WHERE id = p_doc_id;
  RETURN p_doc_id;
END;
$$;

REVOKE ALL ON FUNCTION app.delete_document(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.delete_document(uuid) TO securerag_app;
