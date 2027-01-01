-- Disposable local demo only. Bootstrap once in an empty PostgreSQL database.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE demo_indexer LOGIN PASSWORD 'synthetic-indexer';
CREATE ROLE demo_reader LOGIN PASSWORD 'synthetic-reader';

-- Organization & role inheritance edges: child inherits visibility of parent.
-- 3-tier org tree: gd_prov (province) -> gz_city (city) -> th_county (county) -> staff (base),
-- plus functional departments lab -> staff and finance -> staff.
CREATE TABLE hierarchy(child text PRIMARY KEY, parent text);
INSERT INTO hierarchy VALUES
  ('staff', null),
  ('lab', 'staff'),
  ('finance', 'staff'),
  ('th_county', 'staff'),
  ('gz_city', 'th_county'),
  ('gd_prov', 'gz_city');

CREATE MATERIALIZED VIEW role_scope_mv AS
WITH RECURSIVE allowed(principal, scope) AS (
  SELECT child, child FROM hierarchy
  UNION
  SELECT a.principal, h.parent
  FROM allowed a
  JOIN hierarchy h ON h.child = a.scope
  WHERE h.parent IS NOT NULL
)
SELECT DISTINCT principal, scope FROM allowed;

CREATE UNIQUE INDEX idx_role_scope_mv ON role_scope_mv (principal, scope);

CREATE TABLE revisions(doc text PRIMARY KEY, rev bigint NOT NULL, payload jsonb NOT NULL);
CREATE TABLE chunks(
  doc text NOT NULL REFERENCES revisions(doc), rev bigint NOT NULL,
  part int NOT NULL, audience text NOT NULL REFERENCES hierarchy(child),
  title text NOT NULL, body text NOT NULL, embedding vector(512),
  PRIMARY KEY(doc,part)
);
CREATE TABLE receipts(id uuid PRIMARY KEY, outcome text NOT NULL);

GRANT SELECT ON hierarchy, role_scope_mv TO demo_reader;
GRANT SELECT,INSERT,UPDATE,DELETE ON chunks,revisions,receipts TO demo_indexer;
GRANT SELECT ON chunks TO demo_reader;

ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
CREATE POLICY indexing ON chunks TO demo_indexer USING (true) WITH CHECK (true);

-- Default-deny + multi-role union backed by the materialized permission view.
-- If lab.roles is unset or empty, the array is empty and 0 rows are returned even for SELECT * FROM chunks.
CREATE POLICY visible ON chunks FOR SELECT TO demo_reader USING (
  EXISTS (
    SELECT 1
    FROM role_scope_mv m
    WHERE m.principal = ANY(
      COALESCE(string_to_array(NULLIF(current_setting('lab.roles', true), ''), ','), ARRAY[]::text[])
    )
    AND m.scope = chunks.audience
  )
);
