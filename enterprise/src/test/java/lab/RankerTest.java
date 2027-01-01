package lab;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import static org.assertj.core.api.Assertions.assertThat;

class RankerTest {
    private final List<Ranker.Chunk> rows=List.of(
            new Ranker.Chunk("a",2,1,"出行","报销发票",.75),
            new Ranker.Chunk("b",1,2,"车票","出行费用",null));

    @Test void noInventedVectors() {
        assertThat(Ranker.semantic(rows)).containsOnlyKeys("a@2#1");
        assertThat(Ranker.semantic(List.of())).isEmpty();
    }

    @Test void lexicalIncludesTitle() {
        assertThat(Ranker.lexical("车票",rows)).containsOnlyKeys("b@1#2");
        assertThat(Ranker.tokens("出行管理 API")).containsExactly("出行","行管","管理","api");
    }

    @Test void fusionKeepsProvenance() {
        var hits=Ranker.combine("出行",rows,Map.of("a@2#1",2,"b@1#2",1),Ranker.semantic(rows));
        assertThat(hits.get(0).citation()).isEqualTo("a@2#1");
        assertThat(hits.get(0).vectorRank()).isEqualTo(1);
        assertThat(hits.get(0).lexicalRank()).isEqualTo(2);
    }

    @Test void validateBeforeQueue() {
        assertThat(new Service.Document("demo",1,"lab","title",null).valid()).isTrue();
        assertThat(new Service.Document("demo",1,"gd_prov","title","text").valid()).isTrue();
        assertThat(new Service.Document("demo",1,"gz_city","title","text").valid()).isTrue();
        assertThat(new Service.Document("demo",1,"th_county","title","text").valid()).isTrue();
        assertThat(new Service.Document("demo",1,"admin","title","text").valid()).isFalse();
        assertThat(new Service.Document("demo",0,"lab","title","text").valid()).isFalse();
        assertThat(Service.ACCESS).containsEntry("Bearer demo-city-auditor", "gz_city,finance")
                .containsEntry("Bearer demo-no-claims", "");
    }
}
