#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EC Site API Integration System
楽天・Yahoo!ショッピング・各家電量販店のAPI/スクレイピング統合
"""

import requests
import json
import time
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import urllib.parse
from dataclasses import dataclass, asdict
import pandas as pd

@dataclass
class Product:
    """商品情報"""
    jan_code: str
    product_name: str
    price: int
    point_rate: float
    point_site_rate: float  # ポイントサイト還元率
    effective_price: int  # 実質価格
    stock_status: str
    delivery_days: int
    shop_name: str
    shop_url: str
    ec_site: str
    campaign_info: str = ""
    coupon_discount: int = 0
    is_sale: bool = False
    sale_end_date: Optional[str] = None
    is_used: bool = False  # 中古品フラグ
    
    def calculate_effective_price(self) -> int:
        """実質価格を計算"""
        total_rate = self.point_rate + self.point_site_rate
        discount = self.price * total_rate + self.coupon_discount
        return int(self.price - discount)


class RakutenAPI:
    """楽天市場API連携クラス"""
    
    BASE_URL = "https://app.rakuten.co.jp/services/api"
    
    def __init__(self, app_id: Optional[str] = None):
        """
        Args:
            app_id: 楽天アプリID（無料枠）
                   取得方法: https://webservice.rakuten.co.jp/
        """
        # デモモード：APIキーなしでも動作（実際のAPIは要登録）
        self.app_id = app_id or "DEMO_APP_ID"
        self.is_demo = app_id is None
        
    def search_by_jan(self, jan_code: str) -> List[Product]:
        """JANコードで商品検索"""
        if self.is_demo:
            return self._demo_search(jan_code)
        
        endpoint = f"{self.BASE_URL}/IchibaItem/Search/20170706"
        params = {
            'applicationId': self.app_id,
            'keyword': jan_code,
            'hits': 30,
            'sort': '+itemPrice',  # 価格が安い順
            'availability': 1,  # 在庫あり
        }
        
        try:
            response = requests.get(endpoint, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            products = []
            for item in data.get('Items', []):
                item_data = item['Item']
                
                # ポイント還元率を計算
                point_rate = item_data.get('pointRate', 1) / 100  # 通常1%
                
                # キャンペーン情報を取得
                campaign_info = ""
                if item_data.get('shopOfTheYearFlag'):
                    campaign_info = "ショップ・オブ・ザ・イヤー受賞店"
                
                # お買い物マラソン期間中かチェック
                is_marathon = self._check_marathon_period()
                if is_marathon:
                    campaign_info += " / お買い物マラソン対象"
                    point_rate += 0.09  # 最大10倍（+9%）
                
                # スーパーDEAL対象かチェック
                if 'dealRank' in item_data:
                    deal_rate = item_data.get('pointRateEndDate', 0)
                    if deal_rate > 0:
                        campaign_info += f" / スーパーDEAL {deal_rate}%"
                        point_rate += deal_rate / 100
                
                # ポイントサイト還元（モッピー 1.0%）
                point_site_rate = 0.01
                
                # 中古品判定
                is_used = self._is_used_product(item_data)
                
                product = Product(
                    jan_code=jan_code,
                    product_name=item_data['itemName'],
                    price=item_data['itemPrice'],
                    point_rate=point_rate,
                    point_site_rate=point_site_rate,
                    effective_price=0,  # あとで計算
                    stock_status="在庫あり",
                    delivery_days=self._extract_delivery_days(item_data),
                    shop_name=item_data['shopName'],
                    shop_url=item_data['itemUrl'],
                    ec_site="楽天市場",
                    campaign_info=campaign_info,
                    is_sale='salePrice' in item_data,
                    is_used=is_used,
                )
                product.effective_price = product.calculate_effective_price()
                products.append(product)
            
            return products
            
        except Exception as e:
            print(f"❌ 楽天API エラー: {e}")
            return []
    
    def _check_marathon_period(self) -> bool:
        """お買い物マラソン期間中かチェック"""
        # 実際はRakuten APIの calendar endpoint を使う
        # ここではデモとして固定期間を設定
        now = datetime.now()
        marathon_start = datetime(2026, 3, 20, 20, 0)
        marathon_end = datetime(2026, 3, 26, 1, 59)
        return marathon_start <= now <= marathon_end
    
    def _extract_delivery_days(self, item_data: Dict) -> int:
        """配送日数を抽出"""
        # 'shipOverseasFlag', 'postageFlag' などから判定
        return 3  # デフォルト3日
    
    def _is_used_product(self, item_data: Dict) -> bool:
        """中古品か判定"""
        name = item_data.get('itemName', '').lower()
        used_keywords = ['中古', 'used', '開封済', '再生品', 'リファビッシュ', 
                         'refurbished', 'アウトレット', '訳あり', 'ジャンク']
        return any(kw in name for kw in used_keywords)
    
    def _demo_search(self, jan_code: str) -> List[Product]:
        """デモモード：サンプルデータを返す"""
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】楽天サンプル商品 {jan_code}",
                price=50000,
                point_rate=0.15,  # 15%還元
                point_site_rate=0.01,  # モッピー1%
                effective_price=42000,
                stock_status="在庫あり",
                delivery_days=3,
                shop_name="デモショップ楽天店",
                shop_url="https://rakuten.co.jp/demo",
                ec_site="楽天市場",
                campaign_info="お買い物マラソン対象 / スーパーDEAL 5%",
                is_sale=True,
            )
        ]


class YahooShoppingAPI:
    """Yahoo!ショッピングAPI連携クラス"""
    
    BASE_URL = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"
    
    def __init__(self, app_id: Optional[str] = None):
        """
        Args:
            app_id: Yahoo! Client ID（無料枠）
                   取得方法: https://e.developer.yahoo.co.jp/register
        """
        self.app_id = app_id or "DEMO_APP_ID"
        self.is_demo = (app_id is None) or (app_id == "DEMO_APP_ID")
    
    def search_by_jan(self, jan_code: str) -> List[Product]:
        """JANコードで商品検索"""
        if self.is_demo:
            return self._demo_search(jan_code)
        
        params = {
            'appid': self.app_id,
            'jan_code': jan_code,
            'results': 30,
            'sort': '+price',  # 価格が安い順
        }
        
        try:
            response = requests.get(self.BASE_URL, params=params, timeout=10)
            
            # デバッグ情報を表示
            print(f"  リクエストURL: {response.url[:100]}...")
            print(f"  ステータスコード: {response.status_code}")
            
            response.raise_for_status()
            data = response.json()
            
            products = []
            for hit in data.get('hits', []):
                # ポイント還元率（PayPayボーナス）
                point_rate = 0.20  # 基本20%（5のつく日）
                
                # ポイントサイト還元（@nifty 1.2%）
                point_site_rate = 0.012
                
                # キャンペーン情報
                campaign_info = ""
                if self._is_5_day():
                    campaign_info = "5のつく日 +4%"
                    point_rate += 0.04
                
                if self._is_sunday():
                    campaign_info += " / 日曜日 +5%"
                    point_rate += 0.05
                
                # 中古品判定
                is_used = self._is_used_product(hit)
                
                product = Product(
                    jan_code=jan_code,
                    product_name=hit['name'],
                    price=int(hit['price']),
                    point_rate=point_rate,
                    point_site_rate=point_site_rate,
                    effective_price=0,
                    stock_status="在庫あり" if hit.get('inStock') else "在庫なし",
                    delivery_days=self._extract_delivery_days(hit),
                    shop_name=hit['seller']['name'],
                    shop_url=hit['url'],
                    ec_site="Yahoo!ショッピング",
                    campaign_info=campaign_info,
                    is_sale='sale' in hit.get('priceLabel', {}).get('discount', ''),
                    is_used=is_used,
                )
                product.effective_price = product.calculate_effective_price()
                products.append(product)
            
            return products
            
        except Exception as e:
            print(f"❌ Yahoo!ショッピングAPI エラー: {e}")
            return []
    
    def _is_5_day(self) -> bool:
        """5のつく日かチェック"""
        day = datetime.now().day
        return day % 5 == 0
    
    def _is_sunday(self) -> bool:
        """日曜日かチェック"""
        return datetime.now().weekday() == 6
    
    def _extract_delivery_days(self, hit: Dict) -> int:
        """配送日数を抽出"""
        return 3
    
    def _is_used_product(self, hit: Dict) -> bool:
        """中古品か判定"""
        name = hit.get('name', '').lower()
        used_keywords = ['中古', 'used', '開封済', '再生品', 'リファビッシュ', 
                         'refurbished', 'アウトレット', '訳あり', 'ジャンク']
        return any(kw in name for kw in used_keywords)
    
    def _demo_search(self, jan_code: str) -> List[Product]:
        """デモモード"""
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】Yahoo!サンプル商品 {jan_code}",
                price=48000,
                point_rate=0.20,  # 20%還元
                point_site_rate=0.012,  # @nifty 1.2%
                effective_price=37824,
                stock_status="在庫あり",
                delivery_days=2,
                shop_name="デモストアYahoo!店",
                shop_url="https://shopping.yahoo.co.jp/demo",
                ec_site="Yahoo!ショッピング",
                campaign_info="5のつく日 +4%",
                is_sale=False,
            )
        ]


class BiccameraScraper:
    """ビックカメラ.com スクレイピング"""
    
    BASE_URL = "https://www.biccamera.com"
    
    def search_by_jan(self, jan_code: str) -> List[Product]:
        """JANコードで商品検索（スクレイピング）"""
        # 実装はPlaywright/Seleniumが必要
        # ここではデモデータを返す
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】ビックカメラ商品 {jan_code}",
                price=52000,
                point_rate=0.15,  # 基本15%還元
                point_site_rate=0.005,  # ポイントサイト0.5%
                effective_price=44070,
                stock_status="在庫あり",
                delivery_days=2,
                shop_name="ビックカメラ.com",
                shop_url="https://www.biccamera.com/demo",
                ec_site="ビックカメラ",
                campaign_info="ポイント15%還元",
                is_sale=False,
            )
        ]


class JoshinScraper:
    """Joshin webショップ スクレイピング"""
    
    BASE_URL = "https://joshin.jp"
    
    def search_by_jan(self, jan_code: str) -> List[Product]:
        """JANコードで商品検索"""
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】Joshin商品 {jan_code}",
                price=49800,
                point_rate=0.13,  # 基本13%還元
                point_site_rate=0.005,
                effective_price=43281,
                stock_status="在庫あり",
                delivery_days=3,
                shop_name="Joshin webショップ",
                shop_url="https://joshin.jp/demo",
                ec_site="Joshin",
                campaign_info="ポイント13%還元",
                is_sale=False,
            )
        ]


class EdionScraper:
    """エディオン スクレイピング"""
    
    def search_by_jan(self, jan_code: str) -> List[Product]:
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】エディオン商品 {jan_code}",
                price=51000,
                point_rate=0.10,
                point_site_rate=0.005,
                effective_price=45450,
                stock_status="在庫あり",
                delivery_days=4,
                shop_name="エディオンネットショップ",
                shop_url="https://edion.com/demo",
                ec_site="エディオン",
                campaign_info="",
                is_sale=False,
            )
        ]


class YamadaScraper:
    """ヤマダウェブコム スクレイピング"""
    
    def search_by_jan(self, jan_code: str) -> List[Product]:
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】ヤマダ商品 {jan_code}",
                price=50500,
                point_rate=0.10,
                point_site_rate=0.005,
                effective_price=45000,
                stock_status="在庫あり",
                delivery_days=3,
                shop_name="ヤマダウェブコム",
                shop_url="https://yamada-denkiweb.com/demo",
                ec_site="ヤマダ電機",
                campaign_info="",
                is_sale=False,
            )
        ]


class ECCurrentScraper:
    """ECカレント スクレイピング"""
    
    def search_by_jan(self, jan_code: str) -> List[Product]:
        return [
            Product(
                jan_code=jan_code,
                product_name=f"【デモ】ECカレント商品 {jan_code}",
                price=47500,
                point_rate=0.05,
                point_site_rate=0.005,
                effective_price=44887,
                stock_status="在庫あり",
                delivery_days=5,
                shop_name="ECカレント",
                shop_url="https://ec-current.com/demo",
                ec_site="ECカレント",
                campaign_info="",
                is_sale=False,
            )
        ]


class UnifiedECSearcher:
    """統合EC検索システム"""
    
    def __init__(self, rakuten_app_id: Optional[str] = None, yahoo_app_id: Optional[str] = None):
        self.rakuten = RakutenAPI(rakuten_app_id)
        self.yahoo = YahooShoppingAPI(yahoo_app_id)
        self.biccamera = BiccameraScraper()
        self.joshin = JoshinScraper()
        self.edion = EdionScraper()
        self.yamada = YamadaScraper()
        self.eccurrent = ECCurrentScraper()
        
        # 買取価格データベース
        self.buyback_db = self._load_buyback_db()
    
    def _load_buyback_db(self) -> Dict[str, int]:
        """買取価格データベースを読み込み"""
        try:
            with open('/mnt/user-data/outputs/buyback_database.json', 'r') as f:
                return json.load(f)
        except:
            return {}
    
    def search_all_sites(self, jan_code: str, enabled_sites: Optional[List[str]] = None) -> List[Product]:
        """全ECサイトを横断検索"""
        if enabled_sites is None:
            enabled_sites = ['rakuten', 'yahoo', 'biccamera', 'joshin', 'edion', 'yamada', 'eccurrent']
        
        all_products = []
        
        print(f"🔍 JANコード {jan_code} を検索中...")
        
        if 'rakuten' in enabled_sites:
            print("  📦 楽天市場を検索中...")
            all_products.extend(self.rakuten.search_by_jan(jan_code))
        
        if 'yahoo' in enabled_sites:
            print("  📦 Yahoo!ショッピングを検索中...")
            all_products.extend(self.yahoo.search_by_jan(jan_code))
        
        if 'biccamera' in enabled_sites:
            print("  📦 ビックカメラを検索中...")
            all_products.extend(self.biccamera.search_by_jan(jan_code))
        
        if 'joshin' in enabled_sites:
            print("  📦 Joshinを検索中...")
            all_products.extend(self.joshin.search_by_jan(jan_code))
        
        if 'edion' in enabled_sites:
            print("  📦 エディオンを検索中...")
            all_products.extend(self.edion.search_by_jan(jan_code))
        
        if 'yamada' in enabled_sites:
            print("  📦 ヤマダ電機を検索中...")
            all_products.extend(self.yamada.search_by_jan(jan_code))
        
        if 'eccurrent' in enabled_sites:
            print("  📦 ECカレントを検索中...")
            all_products.extend(self.eccurrent.search_by_jan(jan_code))
        
        print(f"✅ 検索完了：{len(all_products)}件")
        return all_products
    
    def calculate_profit(self, jan_code: str, enabled_sites: Optional[List[str]] = None, exclude_used: bool = True) -> pd.DataFrame:
        """利益計算を実行
        
        Args:
            jan_code: JANコード
            enabled_sites: 有効なECサイトリスト
            exclude_used: Trueの場合、中古品を除外する
        """
        products = self.search_all_sites(jan_code, enabled_sites)
        
        # 中古品フィルター
        if exclude_used:
            original_count = len(products)
            products = [p for p in products if not p.is_used]
            filtered_count = original_count - len(products)
            if filtered_count > 0:
                print(f"⚠️ 中古品{filtered_count}件を除外しました")
        
        # 買取価格を取得
        buyback_price = self.buyback_db.get(jan_code, 0)
        
        if buyback_price == 0:
            print(f"⚠️ JANコード {jan_code} の買取価格が見つかりません")
            return pd.DataFrame()
        
        results = []
        for product in products:
            profit_amount = buyback_price - product.effective_price
            profit_rate = (profit_amount / product.effective_price * 100) if product.effective_price > 0 else 0
            
            results.append({
                'ECサイト': product.ec_site,
                'ショップ名': product.shop_name,
                '表示価格': f"¥{product.price:,}",
                'EC還元率': f"{product.point_rate*100:.1f}%",
                'ポイントサイト還元': f"{product.point_site_rate*100:.1f}%",
                '総還元率': f"{(product.point_rate + product.point_site_rate)*100:.1f}%",
                '実質価格': f"¥{product.effective_price:,}",
                '買取価格': f"¥{buyback_price:,}",
                '利益額': f"¥{profit_amount:,}",
                '利益率': f"{profit_rate:.1f}%",
                '在庫': product.stock_status,
                '配送日数': f"{product.delivery_days}日",
                'キャンペーン': product.campaign_info,
                'URL': product.shop_url,
            })
        
        df = pd.DataFrame(results)
        
        # 利益率でソート
        df['_利益率数値'] = df['利益率'].str.replace('%', '').astype(float)
        df = df.sort_values('_利益率数値', ascending=False).drop('_利益率数値', axis=1)
        
        return df


# ========================================
# 実行例
# ========================================

def main():
    """メイン実行"""
    print("="*80)
    print("🔧 EC Site API Integration System")
    print("="*80)
    print()
    
    # 統合検索システムを初期化
    searcher = UnifiedECSearcher()
    
    # デモ：Nintendo Switch Pro コントローラー
    jan_code = "4902370517392"
    
    print(f"📊 利益計算実行：JANコード {jan_code}")
    print()
    
    # 全サイト検索＋利益計算
    df = searcher.calculate_profit(jan_code)
    
    if not df.empty:
        print("\n🎯 利益商品ランキング")
        print("="*80)
        print(df.to_string(index=False))
        
        # 最安値を抽出
        best = df.iloc[0]
        print("\n" + "="*80)
        print("🔥 最もお得な購入先")
        print("="*80)
        print(f"ECサイト: {best['ECサイト']}")
        print(f"ショップ: {best['ショップ名']}")
        print(f"実質価格: {best['実質価格']} （総還元率: {best['総還元率']}）")
        print(f"利益額: {best['利益額']} （利益率: {best['利益率']}）")
        print(f"キャンペーン: {best['キャンペーン']}")
        print(f"URL: {best['URL']}")
    else:
        print("❌ 利益商品が見つかりませんでした")
    
    print("\n" + "="*80)
    print("✅ 実行完了")
    print("="*80)


if __name__ == "__main__":
    main()
