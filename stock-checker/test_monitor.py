import copy
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import os
import time
import io
from contextlib import redirect_stdout
from monitor import parse_alo, parse_lulu_sizes, parse_lulu_colors, product_changes, collection_changes, normalize_size, ShopError, run, choose_setup_chat, telegram_chat_setup

ALERTS = {k: True for k in ("restock","sold_out","new_color","new_size","price","initial_stock")}
PRODUCT = {"name":"Jacket","url":"https://www.example.com","sizes":["L"]}
URL = "https://www.eu.lululemon.com/en-lu/p/test/prod1.html"
DOM = {"colors":[{"id":"0001","name":"Black","selected":True,"price":"Total €168"}, {"id":"1234","name":"Blue","selected":False,"price":"Total €134"}],
       "sizes":[{"size":"L","label":"L (Sold Out)","disabled":True},{"size":"M","label":"M","disabled":False}]}

def snapshot(available=False, price="€168"):
    return {"colors":{"0001":"Black"},"variants":{"0001:L":{"color_id":"0001","color":"Black","size":"L","available":available,"price":price,"url":URL}}}

class MonitorTests(unittest.TestCase):
    def test_lulu_parser(self):
        colors=parse_lulu_colors(DOM)
        rows=parse_lulu_sizes(DOM,"0001",colors["0001"],URL,PRODUCT)
        self.assertEqual(list(rows),["0001:L"])
        self.assertFalse(rows["0001:L"]["available"])
        self.assertEqual(rows["0001:L"]["price"],"€168")
        with self.assertRaises(ShopError):
            parse_lulu_sizes(DOM,"1234",colors["1234"],URL,PRODUCT)
    def test_lulu_duplicate_swatch(self):
        d=copy.deepcopy(DOM)
        d["colors"].append({**d["colors"][0],"selected":False})
        self.assertTrue(parse_lulu_colors(d)["0001"]["selected"])
    def test_alo_variants(self):
        d={"variants":[{"option1":"Espresso","option2":"L","available":True,"price":19800,"id":2},
                       {"option1":"Espresso","option2":"M","available":False,"price":19800,"id":1}],
           "options":[{"name":"Color","position":1},{"name":"Size","position":2}]}
        color,rows=parse_alo(d,"https://www.aloyoga.com/fr-be/products/test-espresso",PRODUCT)
        self.assertEqual(color,"Espresso")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows["test-espresso:L"]["price"],"€198,00")
        self.assertTrue(rows["test-espresso:L"]["available"])
        self.assertIn("variant=2", rows["test-espresso:L"]["url"])
    def test_restock_no_repeat(self):
        old,_=product_changes(PRODUCT,None,snapshot(False),ALERTS)
        new,lines=product_changes(PRODUCT,old,snapshot(True),ALERTS)
        self.assertTrue(any("RESTOCK" in line for line in lines))
        self.assertEqual(product_changes(PRODUCT,new,snapshot(True),ALERTS)[1],[])
    def test_initial_and_sold_out(self):
        old,lines=product_changes(PRODUCT,None,snapshot(True),ALERTS)
        self.assertIn("Nu beschikbaar",lines[0])
        new,lines=product_changes(PRODUCT,old,snapshot(False),ALERTS)
        self.assertIn("Uitverkocht",lines[0])
    def test_missing_not_soldout(self):
        old=snapshot(True)
        new,lines=product_changes(PRODUCT,old,{"colors":{},"variants":{}},ALERTS)
        self.assertEqual(lines,[])
        self.assertEqual(new,old)
    def test_price(self):
        new,lines=product_changes(PRODUCT,snapshot(True),snapshot(True,"€125"),ALERTS)
        self.assertTrue(any("Prijs" in line and "€125" in line for line in lines))
        new,lines=product_changes(PRODUCT,new,snapshot(True,None),ALERTS)
        self.assertEqual(new["variants"]["0001:L"]["price"],"€125")
        self.assertEqual(lines,[])
    def test_color(self):
        current=snapshot(True)
        current["colors"]["1234"]="Blue"
        new,lines=product_changes(PRODUCT,snapshot(True),current,ALERTS)
        self.assertTrue(any("Nieuwe kleur: Blue" in line for line in lines))
    def test_collection(self):
        one={"a":{"name":"A","url":URL}}
        two={"b":{"name":"B","url":URL}}
        old,lines=collection_changes(None,one,True)
        self.assertEqual(lines,[])
        new,lines=collection_changes(old,two,True)
        self.assertIn("B",lines[0])
        self.assertEqual(collection_changes(new,one,True)[1],[])
    def test_paused_shop_does_not_make_requests(self):
        with TemporaryDirectory() as d:
            config=Path(d)/"config.json"
            config.write_text(json.dumps({"products":[{"id":"lulu","shop":"lululemon","name":"Jacket","url":"https://www.eu.lululemon.com/en-lu/p/test/prod1.html","sizes":["L"]}],"collections":[],"alerts":ALERTS,"paused_shops":{"lululemon":"HTTP 403"}}))
            with patch("monitor.Lulu.product") as fetch:
                result=run(Namespace(config=str(config),state=str(Path(d)/"state.json"),dry_run=True,telegram_test=False,only=None))
                self.assertEqual(result,0)
                fetch.assert_not_called()
    def test_setup_chat_filters_other_messages(self):
        now=200000
        def message(chat_id, text="/stockalert_setup", kind="private", date=now):
            return {"message":{"chat":{"type":kind,"id":chat_id},"from":{"id":chat_id,"is_bot":False},"text":text,"date":date}}
        updates=[message(111),message(222,"/start"),message(333,kind="group"),message(444,date=now-901),message(111)]
        self.assertEqual(choose_setup_chat(updates,now),111)
        with self.assertRaises(ShopError):
            choose_setup_chat([message(111),message(222)],now)
        with self.assertRaises(ShopError):
            choose_setup_chat([message(111,date=now-901)],now)

    def test_setup_only_sends_to_private_chat_and_hides_id(self):
        now=int(time.time())
        updates=[{"message":{"chat":{"type":"private","id":123456789},"from":{"id":123456789,"is_bot":False},"text":"/stockalert_setup","date":now}}]
        with patch.dict(os.environ,{"TELEGRAM_BOT_TOKEN":"123:fake_test_only"}), patch("monitor.telegram_api",side_effect=[updates,{}]) as api:
            output=io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(telegram_chat_setup(),0)
            self.assertNotIn("123456789",output.getvalue())
            self.assertNotIn("fake_test_only",output.getvalue())
            self.assertEqual(api.call_args_list[1].args[1],"sendMessage")
            self.assertEqual(api.call_args_list[1].args[2]["chat_id"],123456789)
    def test_sizes(self):
        self.assertEqual(normalize_size("xxxl"),"3XL")
        self.assertEqual(normalize_size("xxl"),"2XL")

if __name__=="__main__":
    unittest.main()
