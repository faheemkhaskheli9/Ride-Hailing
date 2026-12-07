package pk.transit.app;
import java.util.*;
public final class Route {
 public final String id, city, mode, name, source;
 public final List<String> stops;
 public final Integer minFare, maxFare;
 public final boolean verified;
 public Route(String id,String city,String mode,String name,List<String> stops,Integer minFare,Integer maxFare,String source,boolean verified) {
  if(stops.size()<2 || (minFare==null)!=(maxFare==null) || (minFare!=null && (minFare<0 || maxFare<minFare))) throw new IllegalArgumentException("Invalid route");
  this.id=id;this.city=city;this.mode=mode;this.name=name;this.stops=Collections.unmodifiableList(new ArrayList<>(stops));this.minFare=minFare;this.maxFare=maxFare;this.source=source;this.verified=verified;
 }
 private static String norm(String s){return s.trim().toLowerCase(Locale.ROOT);}
 public boolean matches(String from,String to,String cityFilter,String modeFilter){
  if(!cityFilter.isEmpty()&&!norm(city).equals(norm(cityFilter)))return false;
  if(!modeFilter.isEmpty()&&!mode.equals(modeFilter))return false;
  String a=norm(from),b=norm(to);
  if(a.isEmpty()&&b.isEmpty())return true;
  for(int i=0;i<stops.size();i++){
   if(!a.isEmpty()&&!norm(stops.get(i)).contains(a))continue;
   if(b.isEmpty())return true;
   for(int j=a.isEmpty()?i:i+1;j<stops.size();j++)if(norm(stops.get(j)).contains(b))return true;
  }
  return false;
 }
 public String fare(){return minFare==null?"Fare unavailable":(verified?"PKR ":"Illustrative only: PKR ")+minFare+(minFare.equals(maxFare)?"":"–"+maxFare);}
}
