-- Disposable local demo only. Bootstrap once in an empty PostgreSQL database.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE demo_indexer LOGIN PASSWORD 'synthetic-indexer';
CREATE ROLE demo_reader LOGIN PASSWORD 'synthetic-reader';
CREATE TABLE hierarchy(child text PRIMARY KEY, parent text);
INSERT INTO hierarchy VALUES ('staff',null),('lab','staff'),('finance','staff');
CREATE TABLE revisions(doc text PRIMARY KEY, rev bigint NOT NULL, payload jsonb NOT NULL);
CREATE TABLE chunks(
  doc text NOT NULL REFERENCES revisions(doc), rev bigint NOT NULL,
  part int NOT NULL, audience text NOT NULL REFERENCES hierarchy(child),
  title text NOT NULL, body text NOT NULL, embedding vector(512),
  PRIMARY KEY(doc,part)
);
CREATE TABLE receipts(id uuid PRIMARY KEY, outcome text NOT NULL);
GRANT SELECT ON hierarchy TO demo_reader;
GRANT SELECT,INSERT,UPDATE,DELETE ON chunks,revisions,receipts TO demo_indexer;
GRANT SELECT ON chunks TO demo_reader;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
CREATE POLICY indexing ON chunks TO demo_indexer USING (true) WITH CHECK (true);
CREATE POLICY visible ON chunks FOR SELECT TO demo_reader USING (
  audience IN (
    WITH RECURSIVE allowed(name) AS (
      SELECT child FROM hierarchy WHERE child=current_setting('lab.audience',true)
      UNION
      SELECT h.parent FROM hierarchy h JOIN allowed a ON h.child=a.name WHERE h.parent IS NOT NULL
    ) SELECT name FROM allowed
  )
);
