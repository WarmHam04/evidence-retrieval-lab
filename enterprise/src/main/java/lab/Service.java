package lab;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.rabbitmq.client.*;
import jakarta.annotation.PreDestroy;
import java.util.*;
import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@SpringBootApplication
@RestController
public class Service {
    private static final String QUEUE="synthetic.documents";
    static final Set<String> AUDIENCES=Set.of(
            "staff","lab","finance","th_county","gz_city","gd_prov");
    static final Map<String,String> ACCESS=Map.of(
            "Bearer demo-staff","staff",
            "Bearer demo-finance","finance",
            "Bearer demo-lab","lab",
            "Bearer demo-county","th_county",
            "Bearer demo-city","gz_city",
            "Bearer demo-prov","gd_prov",
            "Bearer demo-city-auditor","gz_city,finance",
            "Bearer demo-no-claims","");
    private final Store store;
    private final ObjectMapper json;
    private final Connection connection;
    private final Channel publisher;
    private final Channel worker;

    public record Document(String key, long revision, String audience, String title, String body) {
        boolean valid() {
            return key!=null && key.matches("[a-zA-Z0-9_-]{1,64}") && revision>0 && audience!=null
                    && AUDIENCES.contains(audience) && title!=null && !title.isBlank() && title.length()<=200
                    && (body==null || (!body.isBlank() && body.length()<=100000));
        }
    }

    public Service(ObjectMapper mapper) throws Exception {
        json=mapper;
        store=new Store(mapper);
        var factory=new ConnectionFactory();
        factory.setUri(System.getenv().getOrDefault("AMQP_URL","amqp://demo:synthetic@127.0.0.1:15673"));
        connection=factory.newConnection();
        worker=connection.createChannel();
        publisher=connection.createChannel();
        publisher.confirmSelect();
        worker.queueDeclare(QUEUE+".failed",true,false,false,null);
        worker.queueDeclare(QUEUE,true,false,false,
                Map.of("x-dead-letter-exchange","","x-dead-letter-routing-key",QUEUE+".failed"));
        worker.basicQos(1);
        worker.basicConsume(QUEUE,false,(tag,delivery)->{
            long offset=delivery.getEnvelope().getDeliveryTag();
            try {
                var doc=json.readValue(delivery.getBody(),Document.class);
                if (!doc.valid()) throw new IllegalArgumentException("Invalid document");
                store.ingest(UUID.fromString(delivery.getProperties().getMessageId()),doc);
                worker.basicAck(offset,false);
            } catch (Exception failure) {
                System.err.println("Ingestion failed: "+failure.getClass().getSimpleName());
                worker.basicNack(offset,false,!delivery.getEnvelope().isRedeliver());
            }
        },tag->{});
    }

    private static void admin(String token) {
        if (!"Bearer demo-admin".equals(token)) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
    }

    @PostMapping("/documents")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public synchronized Map<String,UUID> enqueue(@RequestHeader("Authorization") String token,
                                                  @RequestBody Document doc) throws Exception {
        admin(token);
        if (!doc.valid()) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        UUID id=UUID.randomUUID();
        var properties=new AMQP.BasicProperties.Builder().deliveryMode(2).messageId(id.toString()).build();
        publisher.basicPublish("",QUEUE,properties,json.writeValueAsBytes(doc));
        publisher.waitForConfirmsOrDie(5000);
        return Map.of("receipt",id);
    }

    @GetMapping("/receipts/{id}")
    public Map<String,String> status(@RequestHeader("Authorization") String token,@PathVariable UUID id)
            throws Exception {
        admin(token);
        return Map.of("outcome",store.receipt(id));
    }

    @GetMapping("/search")
    public List<Ranker.Hit> search(@RequestHeader("Authorization") String token,@RequestParam String q)
            throws Exception {
        String roles=ACCESS.get(token);
        if (roles==null) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        if (q.isBlank() || q.length()>200) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        return store.search(roles,q.strip());
    }

    /**
     * Executes an unfiltered SELECT with no application WHERE clause (modeling an over-privileged
     * LLM-generated Text2SQL query) to verify database-side RLS default-deny and multi-role union.
     */
    @GetMapping("/unfiltered-sql")
    public List<String> unfilteredSql(@RequestHeader("Authorization") String token) throws Exception {
        String roles=ACCESS.get(token);
        if (roles==null) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        return store.unfilteredCitations(roles);
    }

    @GetMapping("/ready")
    public boolean ready() { return worker.isOpen() && publisher.isOpen(); }

    @PreDestroy
    public void shutdown() throws Exception { connection.close(); }

    public static void main(String[] args) { SpringApplication.run(Service.class,args); }
}
