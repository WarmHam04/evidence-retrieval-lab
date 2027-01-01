package lab;

import java.util.*;
import java.util.regex.Pattern;

final class Ranker {
    record Chunk(String doc, long rev, int part, String title, String body, Double similarity) {
        String id() { return doc + "@" + rev + "#" + part; }
    }
    record Hit(String citation, String title, String excerpt, int lexicalRank, int vectorRank, double score) {}
    private static final Pattern WORD = Pattern.compile("[\\p{IsHan}]+|[a-z0-9]+");

    static List<String> tokens(String text) {
        var result = new ArrayList<String>();
        var m = WORD.matcher(text.toLowerCase(Locale.ROOT));
        while (m.find()) {
            var word = m.group();
            if (word.length() == 1 || word.charAt(0) < 128) result.add(word);
            else for (int i=1; i<word.length(); i++) result.add(word.substring(i-1,i+1));
        }
        return result;
    }

    static Map<String,Integer> rank(Map<String,Double> scores) {
        var keys = new ArrayList<>(scores.keySet());
        keys.sort(Comparator.<String>comparingDouble(scores::get).reversed().thenComparing(k -> k));
        Map<String,Integer> ranks = new HashMap<>();
        for (int i=0; i<keys.size(); i++) ranks.put(keys.get(i), i+1);
        return ranks;
    }

    static Map<String,Integer> lexical(String query, List<Chunk> chunks) {
        var terms = new TreeSet<>(tokens(query));
        var texts = chunks.stream().map(c -> tokens(c.title()+" "+c.title()+" "+c.body())).toList();
        double mean = Math.max(1, texts.stream().mapToInt(List::size).average().orElse(1));
        Map<String,Double> scores = new HashMap<>();
        for (String term : terms) {
            long df = texts.stream().filter(t -> t.contains(term)).count();
            double idf = Math.log(1+(texts.size()-df+.5)/(df+.5));
            for (int i=0; i<texts.size(); i++) {
                var text = texts.get(i);
                int tf = Collections.frequency(text, term);
                if (tf > 0) scores.merge(chunks.get(i).id(),
                        idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * text.size()/mean)), Double::sum);
            }
        }
        return rank(scores);
    }

    static Map<String,Integer> semantic(List<Chunk> chunks) {
        Map<String,Double> scores = new HashMap<>();
        for (var c: chunks) if (c.similarity()!=null && c.similarity()>0) scores.put(c.id(),c.similarity());
        return rank(scores);
    }

    static List<Hit> combine(String query, List<Chunk> chunks, Map<String,Integer> lexical, Map<String,Integer> dense) {
        List<Hit> hits = new ArrayList<>();
        for (var chunk: chunks) {
            int a = lexical.getOrDefault(chunk.id(),0), b = dense.getOrDefault(chunk.id(),0);
            if (a+b == 0) continue;
            double score = (a==0 ? 0 : 1.0/(60+a)) + (b==0 ? 0 : 1.0/(60+b));
            if (chunk.title().contains(query) || chunk.body().contains(query)) score += .001;
            hits.add(new Hit(chunk.id(), chunk.title(), chunk.body(), a, b, score));
        }
        hits.sort(Comparator.comparingDouble(Hit::score).reversed().thenComparing(Hit::citation));
        return hits.stream().limit(8).toList();
    }
}
