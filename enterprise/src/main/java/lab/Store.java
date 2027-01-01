package lab;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.sql.*;
import java.util.*;
import java.util.concurrent.CompletableFuture;

final class Store {
    private final String url = System.getenv().getOrDefault("DB_URL","jdbc:postgresql://127.0.0.1:15432/evidence");
    private final Map<String,List<Double>> vectors;
    private final ObjectMapper json;

    Store(ObjectMapper json) throws Exception {
        this.json = json;
        try (var stream = getClass().getResourceAsStream("/demo-vectors.json")) {
            vectors = json.readValue(stream, new TypeReference<>() {});
        }
    }

    private String vector(String text) {
        var values = vectors.get(text);
        return values == null ? null : values.toString();
    }

    private Connection writer() throws SQLException {
        return DriverManager.getConnection(url, "demo_indexer", "synthetic-indexer");
    }

    String receipt(UUID id) throws SQLException {
        try (var c=writer(); var s=c.prepareStatement("SELECT outcome FROM receipts WHERE id=?")) {
            s.setObject(1,id);
            try (var r=s.executeQuery()) { return r.next()?r.getString(1):"pending"; }
        }
    }

    void ingest(UUID id, Service.Document doc) throws Exception {
        try (var c=writer()) {
            c.setAutoCommit(false);
            try {
                String outcome = apply(c,doc);
                try (var s=c.prepareStatement("INSERT INTO receipts VALUES (?,?) ON CONFLICT DO NOTHING")) {
                    s.setObject(1,id);
                    s.setString(2,outcome);
                    s.executeUpdate();
                }
                c.commit();
            } catch (Exception failure) {
                c.rollback();
                throw failure;
            }
        }
    }

    private String apply(Connection c, Service.Document d) throws Exception {
        String payload=json.writeValueAsString(d);
        // A stale or redelivered event must never resurrect a deleted revision.
        try (var s=c.prepareStatement("""
                INSERT INTO revisions VALUES (?,?,?::jsonb)
                ON CONFLICT (doc) DO UPDATE SET rev=excluded.rev,payload=excluded.payload
                WHERE revisions.rev < excluded.rev
                """)) {
            s.setString(1,d.key()); s.setLong(2,d.revision()); s.setString(3,payload);
            if (s.executeUpdate()==0) {
                try (var check=c.prepareStatement("SELECT rev,payload=?::jsonb FROM revisions WHERE doc=?")) {
                    check.setString(1,payload); check.setString(2,d.key());
                    try (var rows=check.executeQuery()) {
                        rows.next();
                        if (rows.getLong(1)>d.revision()) return "stale";
                        return rows.getBoolean(2)?"duplicate":"conflict";
                    }
                }
            }
        }
        try (var s=c.prepareStatement("DELETE FROM chunks WHERE doc=?")) {
            s.setString(1,d.key()); s.executeUpdate();
        }
        if (d.body()==null) return "deleted";
        try (var s=c.prepareStatement("INSERT INTO chunks VALUES (?,?,?,?,?,?,?::vector)")) {
            int part=0;
            for (String line:d.body().lines().map(String::strip).filter(t->!t.isEmpty()).toList()) {
                s.setString(1,d.key()); s.setLong(2,d.revision()); s.setInt(3,++part);
                s.setString(4,d.audience()); s.setString(5,d.title()); s.setString(6,line);
                s.setString(7,vector(line)); s.addBatch();
                if (part%50==0) s.executeBatch();
            }
            if (part%50!=0) s.executeBatch();
        }
        return "indexed";
    }

    List<Ranker.Hit> search(String rolesCsv, String q) throws SQLException {
        List<Ranker.Chunk> visible = new ArrayList<>();
        try (var c=DriverManager.getConnection(url, "demo_reader", "synthetic-reader")) {
            c.setAutoCommit(false);
            if (rolesCsv != null && !rolesCsv.isBlank()) {
                try (var s=c.prepareStatement("SELECT set_config('lab.roles',?,true)")) {
                    s.setString(1,rolesCsv); s.execute();
                }
            }
            try (var s=c.prepareStatement("SELECT doc,rev,part,title,body,1-(embedding <=> ?::vector) FROM chunks")) {
                s.setString(1,vector(q));
                try (var r=s.executeQuery()) {
                    while (r.next()) visible.add(new Ranker.Chunk(r.getString(1),r.getLong(2),r.getInt(3),
                            r.getString(4),r.getString(5),r.getObject(6,Double.class)));
                }
            }
            c.commit();
        }
        var lexical=CompletableFuture.supplyAsync(()->Ranker.lexical(q,visible));
        var dense=CompletableFuture.supplyAsync(()->Ranker.semantic(visible));
        return Ranker.combine(q,visible,lexical.join(),dense.join());
    }

    List<String> unfilteredCitations(String rolesCsv) throws SQLException {
        List<String> docs = new ArrayList<>();
        try (var c=DriverManager.getConnection(url, "demo_reader", "synthetic-reader")) {
            c.setAutoCommit(false);
            if (rolesCsv != null && !rolesCsv.isBlank()) {
                try (var s=c.prepareStatement("SELECT set_config('lab.roles',?,true)")) {
                    s.setString(1,rolesCsv); s.execute();
                }
            }
            // Deliberately omits any WHERE predicate to test PostgreSQL RLS enforcement against Text2SQL leaks.
            try (var s=c.prepareStatement("SELECT DISTINCT doc || '@' || rev FROM chunks ORDER BY 1");
                 var r=s.executeQuery()) {
                while (r.next()) docs.add(r.getString(1));
            }
            c.commit();
        }
        return docs;
    }
}
