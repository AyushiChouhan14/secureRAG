-- A retrieval that finds nothing is not a denied access and not an error.
-- The old check only allowed allowed, denied, and error.

DO $$
DECLARE
  constraint_name text;
BEGIN
  SELECT con.conname INTO constraint_name
  FROM pg_constraint AS con
  JOIN pg_class AS rel ON rel.oid = con.conrelid
  JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
  WHERE nsp.nspname = 'public'
    AND rel.relname = 'audit_events'
    AND con.contype = 'c'
    AND pg_get_constraintdef(con.oid) ILIKE '%outcome%';

  IF constraint_name IS NOT NULL THEN
    EXECUTE format('ALTER TABLE audit_events DROP CONSTRAINT %I', constraint_name);
  END IF;
END $$;

ALTER TABLE audit_events
  ADD CONSTRAINT audit_events_outcome_check
  CHECK (outcome IN ('allowed', 'denied', 'error', 'no_match'));
