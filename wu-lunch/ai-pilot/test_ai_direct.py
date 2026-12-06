"""Offline tests for the isolated AI experiment (no API key or external request)."""
import unittest
from datetime import date
import json
from unittest.mock import patch
import ai_direct as ai

class DirectAITests(unittest.TestCase):
    def test_eleven_restaurants_have_explicit_original_sources(self):
        self.assertEqual(len(ai.SOURCES),11)
        self.assertEqual(len(ai.SOURCES["baschly"]),2)
        self.assertIn("wochenmenu",ai.SOURCES["topfdeckel"][1])
        self.assertTrue(all(url.startswith("https://") for urls in ai.SOURCES.values() for url in urls))

    def test_generic_html_preserves_headers_prices_and_tables(self):
        html=b"""<html><head><script>TRICK</script></head><body>
        <nav>Navigation</nav><main><h2>Mittagsmenue</h2>
        <table><tr><th>Portion</th><th>Preis</th></tr>
        <tr><td>klein</td><td>7,50</td></tr></table>
        <img alt="Lunch Speisekarte" src="/menu.jpg"></main></body></html>"""
        cleaned,truncated=ai.generic_html_for_model(html)
        self.assertFalse(truncated)
        for part in ('<table>','<th>Preis</th>','7,50','alt="Lunch Speisekarte"'):
            self.assertIn(part,cleaned)
        self.assertNotIn("TRICK",cleaned)

    def test_model_schema_is_strict(self):
        self.assertFalse(ai.SCHEMA["additionalProperties"])
        self.assertEqual(set(ai.SCHEMA["properties"]),set(ai.SCHEMA["required"]))
        self.assertFalse(ai.ITEM_SCHEMA["additionalProperties"])

    def test_unverified_missing_price_is_not_rejected(self):
        item={"date":"2026-11-06","name":"Suppe mit Hauptgericht",
              "category":"Menue","portion":None,"price_eur":None,
              "included_items":["Suppe"],"extra_costs":[],
              "source_url":ai.SOURCES["campus"][0],"evidence_excerpt":"Suppe mit Hauptgericht",
              "confidence":"medium"}
        res={"status":"found","period":"2026-11-02 bis 2026-11-06","notes":"",
             "warnings":[],"items":[item]}
        sources=[{"url":ai.SOURCES["campus"][0],"fetched":True}]
        self.assertEqual(ai.validate(res,sources,date(2026,11,2),"campus"),[])

    def test_wrong_week_or_unknown_source_are_flagged(self):
        entry={"date":"2026-10-30","name":"Spaghetti Pomodoro",
               "category":"Menu","portion":None,"price_eur":12.0,
               "included_items":[],"extra_costs":[],
               "source_url":"https://evil.example/test",
               "evidence_excerpt":"Spaghetti Pomodoro € 12","confidence":"high"}
        res={"status":"found","period":None,"notes":"","warnings":[],"items":[entry]}
        problems=ai.validate(res,[{"url":ai.SOURCES["lia"][0],"fetched":True}],date(2026,11,2),"lia")
        self.assertTrue(any("unbekannte Quelle" in p for p in problems))
        self.assertTrue(any("außerhalb" in p for p in problems))

    def test_half_greater_than_whole_flagged(self):
        def item(portion,price):
            return {"date":"2026-11-06","name":"Pizza",
                    "category":"Pizza","portion":portion,"price_eur":price,
                    "included_items":[],"extra_costs":[],
                    "source_url":ai.SOURCES["lia"][0],
                    "evidence_excerpt":"Pizza mit Aufpreis",
                    "confidence":"high"}
        res={"status":"found","period":None,"notes":"","warnings":[],
             "items":[item("halb",13),item("ganz",10)]}
        self.assertTrue(any("kleine/halbe" in p for p in ai.validate(
            res,[{"url":ai.SOURCES["lia"][0],"fetched":True}],date(2026,11,2),"lia")))

    def test_api_decodes_structured_response(self):
        payload={"status":"not_published","period":None,"notes":"","warnings":[],"items":[]}
        sent=[]
        def send(key,params):
            sent.append((key,params))
            return ai.claude_ai.fake_answer(payload,usage={"input_tokens":100,"output_tokens":40,
                                                            "cache_read_input_tokens":90})
        source=[{"role":"user","content":[{"type":"text","text":"QUELLE"}]}]
        with patch.object(ai.claude_ai,"send",side_effect=send):
            result,usage=ai.call_model("fake-key",ai.claude_ai.HARD,source,cache_prefix=True)
        self.assertEqual(result["status"],"not_published")
        self.assertEqual((usage["input_tokens"],usage["cache_read_input_tokens"]),(100,90))
        key,params=sent[0]
        self.assertEqual((key,params["model"]),("fake-key",ai.claude_ai.HARD))
        self.assertEqual(params["output_config"]["format"]["type"],"json_schema")
        self.assertEqual(params["output_config"]["effort"],"medium")
        # Gleichbleibende Anweisungen und (auf Wunsch) die Originalquelle werden gecacht.
        self.assertEqual(params["system"][0]["cache_control"],{"type":"ephemeral"})
        self.assertEqual(params["messages"][0]["content"][-1]["cache_control"],{"type":"ephemeral"})
        self.assertNotIn("cache_control",source[0]["content"][-1])   # Eingabe bleibt unverändert
        self.assertEqual(params["fallbacks"],"default")
        # Typlisten werden in die von Claude unterstützte Form gebracht.
        self.assertNotIn("'type': ['",str(params["output_config"]["format"]["schema"]))
        self.assertNotIn("fake-key",json.dumps(params))

    def test_unusable_answers_and_api_errors_give_clear_messages(self):
        with self.assertRaisesRegex(ValueError,"abgelehnt"):
            ai.claude_ai.read_json(ai.claude_ai.fake_answer({},stop_reason="refusal"))
        with self.assertRaisesRegex(ValueError,"nicht vollständig"):
            ai.claude_ai.read_json(ai.claude_ai.fake_answer({},stop_reason="max_tokens"))
        with self.assertRaisesRegex(ValueError,"ANTHROPIC_API_KEY fehlt"):
            ai.call_model("",ai.claude_ai.SIMPLE,[])
        with self.assertRaisesRegex(ValueError,"Freigabeliste"):
            ai.call_model("fake-key","anderes-modell",[])
        import anthropic
        try:
            import httpx2 as httpx          # neuere SDK-Versionen
        except ImportError:
            import httpx
        request=httpx.Request("POST","https://api.anthropic.com/v1/messages")
        def failing(error):
            class Stream:
                def __enter__(self):raise error
                def __exit__(self,*args):return False
            class Client:
                def __init__(self,**kwargs):
                    self.options=kwargs
                    self.messages=self.beta=self
                def stream(self,**params):return Stream()
            return Client
        cases=[(anthropic.AuthenticationError("bad",response=httpx.Response(401,request=request),body=None),"Schlüssel abgelaufen – neuen Schlüssel ins Secret ANTHROPIC_API_KEY eintragen"),
               (anthropic.RateLimitError("slow",response=httpx.Response(429,request=request),body=None),"HTTP 429"),
               (anthropic.APIConnectionError(request=request),"nicht erreichbar")]
        for error,expected in cases:
            with patch.object(anthropic,"Anthropic",failing(error)):
                with self.assertRaisesRegex(ValueError,expected) as caught:
                    ai.claude_ai.send("geheimer-schluessel",{"model":ai.claude_ai.SIMPLE})
                self.assertNotIn("geheimer-schluessel",str(caught.exception))

    def test_correction_request_keeps_the_source_and_names_the_findings(self):
        original=[{"role":"user","content":[{"type":"text","text":"QUELLE"}]}]
        follow=ai.correction_inputs(original,{"status":"found","items":[{"name":"Suppe"}]},
                                    ["Preis fehlt [2026-11-16 · Menüoption · Smart Menü]"])
        self.assertEqual(follow[0],original[0])
        self.assertEqual(len(original),1)
        text=follow[-1]["content"][0]["text"]
        for expected in ("NICHT freigegeben","Preis fehlt [2026-11-16 · Menüoption · Smart Menü]",
                         "nichts erfinden",'"name": "Suppe"'):
            self.assertIn(expected,text)

    def test_render_html_escapes_source_data(self):
        report={"week_start":"2026-11-02","checked_at":"now","model":"claude-sonnet-5-5",
                "api_calls":1,"restaurants":{"lia":{"name":"Lia","sources":[],
                "production":{"status":"empty","items":[]},"result":{"status":"found",
                  "notes":"<img src=x onerror=alert(1)>","warnings":[],"items":[]}}}}
        html=ai.html_report(report)
        self.assertIn("&lt;img",html)
        self.assertNotIn("<img src=x",html)

if __name__=="__main__":
    unittest.main()
