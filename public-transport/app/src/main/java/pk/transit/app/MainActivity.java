package pk.transit.app;
import android.app.Activity;
import android.os.Bundle;
import android.graphics.Color;
import android.widget.*;
import android.view.View;
import android.text.*;
import org.json.*;
import java.util.*;
import java.io.*;
public class MainActivity extends Activity {
 private final List<Route> routes=new ArrayList<>();
 private LinearLayout results;
 private EditText from,to;
 private Spinner city,mode;
 private String loadError="";
 private int dp(int x){return Math.round(x*getResources().getDisplayMetrics().density);}
 private TextView label(String text,int size){TextView t=new TextView(this);t.setText(text);t.setTextSize(size);t.setTextColor(Color.rgb(20,40,35));t.setPadding(0,dp(7),0,dp(7));return t;}
 private Spinner spinner(String[] items){Spinner s=new Spinner(this);ArrayAdapter<String> a=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,items);a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);s.setAdapter(a);return s;}
 private EditText field(String hint){EditText e=new EditText(this);e.setHint(hint);e.setSingleLine(true);return e;}
 @Override public void onCreate(Bundle b){super.onCreate(b);
  getWindow().setStatusBarColor(Color.rgb(13,86,65));
  getWindow().setNavigationBarColor(Color.rgb(13,86,65));
  try(InputStream in=getAssets().open("routes.json");ByteArrayOutputStream out=new ByteArrayOutputStream()){
   byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1)out.write(buf,0,n);
   JSONArray data=new JSONArray(out.toString("UTF-8"));List<Route> loaded=new ArrayList<>();
   for(int i=0;i<data.length();i++){JSONObject j=data.getJSONObject(i);JSONArray a=j.getJSONArray("stops");List<String> stops=new ArrayList<>();for(int k=0;k<a.length();k++)stops.add(a.getString(k));
    loaded.add(new Route(j.getString("id"),j.getString("city"),j.getString("mode"),j.getString("name"),stops,j.isNull("minFare")?null:j.getInt("minFare"),j.isNull("maxFare")?null:j.getInt("maxFare"),j.getString("source"),j.getBoolean("verified")));
   }routes.addAll(loaded);
  }catch(Exception e){loadError="Route catalogue could not be loaded.";}
  ScrollView scroll=new ScrollView(this);LinearLayout page=new LinearLayout(this);page.setOrientation(1);page.setPadding(dp(20),dp(24),dp(20),dp(20));page.setBackgroundColor(Color.rgb(246,249,247));scroll.addView(page);setContentView(scroll);
  page.addView(label("Pakistan Transit",30));page.addView(label("Public transport • عوامی ٹرانسپورٹ",18));page.addView(label("DEMO — sample routes only. Do not use for actual travel. No live tracking.",16));
  city=spinner(new String[]{"All cities","Karachi","Lahore","Islamabad","Intercity"});mode=spinner(new String[]{"All modes","Bus","Train","Van"});
  page.addView(label("City / شہر",16));page.addView(city);page.addView(label("Transport / سواری",16));page.addView(mode);
  from=field("From / کہاں سے");to=field("To / کہاں تک");page.addView(from);page.addView(to);
  Button search=new Button(this);search.setText("Find routes / راستے تلاش کریں");page.addView(search);search.setOnClickListener(v->render());
  results=new LinearLayout(this);results.setOrientation(1);page.addView(results);render();
 }
 private String filter(Spinner s){return s.getSelectedItemPosition()==0?"":s.getSelectedItem().toString();}
 private void render(){results.removeAllViews();if(!loadError.isEmpty()){results.addView(label(loadError,18));return;}
  int count=0;for(Route r:routes){if(!r.matches(from.getText().toString(),to.getText().toString(),filter(city),filter(mode)))continue;count++;
   LinearLayout card=new LinearLayout(this);card.setOrientation(1);card.setPadding(dp(14),dp(8),dp(14),dp(12));card.setBackgroundColor(Color.WHITE);
   LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.bottomMargin=dp(12);results.addView(card,p);
   card.addView(label(r.mode+" • "+r.city+" | "+r.name,20));card.addView(label(r.fare(),17));card.addView(label("Stops: "+android.text.TextUtils.join(" → ",r.stops),16));card.addView(label((r.verified?"Verified":"Unverified sample")+" | "+r.source,14));
  }if(count==0)results.addView(label("No matching routes. Try fewer filters or different stop names.",17));
 }
}
