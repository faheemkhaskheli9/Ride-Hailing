package pk.transit.app;
import org.junit.Test;
import static org.junit.Assert.*;
import java.util.Arrays;
public class RouteTest {
 private Route route(){return new Route("1","Karachi","Bus","Demo",Arrays.asList("A","B","C"),50,100,"fixture",false);}
 @Test public void direction(){assertTrue(route().matches("a","c","",""));assertFalse(route().matches("c","a","",""));assertFalse(route().matches("a","a","",""));}
 @Test public void filters(){assertFalse(route().matches("","","Lahore",""));assertFalse(route().matches("","","","Train"));assertTrue(route().matches("","B","Karachi","Bus"));}
 @Test public void fare(){assertEquals("Illustrative only: PKR 50–100",route().fare());assertEquals("Fare unavailable",new Route("2","Karachi","Van","Demo",Arrays.asList("A","B"),null,null,"fixture",false).fare());}
 @Test(expected=IllegalArgumentException.class) public void invalidFare(){new Route("3","Karachi","Bus","Demo",Arrays.asList("A","B"),100,50,"fixture",false);}
}
