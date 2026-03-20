#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
せどり利益スカウター LINE Bot
完全無料版（20人向けプロトタイプ）
"""

from flask import Flask, request, abort
from linebot import LineBotApi, WebhookHandler
from linebot.exceptions import InvalidSignatureError
from linebot.models import (
    MessageEvent, TextMessage, TextSendMessage,
    QuickReply, QuickReplyButton, MessageAction,
    FlexSendMessage, BubbleContainer, BoxComponent,
    TextComponent, ButtonComponent, URIAction
)
import os
import json
import sqlite3
from datetime import datetime
import sys

# 既存のスカウターシステムをインポート
sys.path.append('/home/user')
from ec_api_integration import UnifiedECSearcher

# Flaskアプリ初期化
app = Flask(__name__)

# LINE Bot設定（環境変数から取得）
LINE_CHANNEL_ACCESS_TOKEN = os.getenv('LINE_CHANNEL_ACCESS_TOKEN', 'YOUR_CHANNEL_ACCESS_TOKEN')
LINE_CHANNEL_SECRET = os.getenv('LINE_CHANNEL_SECRET', 'YOUR_CHANNEL_SECRET')

line_bot_api = LineBotApi(LINE_CHANNEL_ACCESS_TOKEN)
handler = WebhookHandler(LINE_CHANNEL_SECRET)

# せどりスカウターエンジン初期化
searcher = UnifiedECSearcher()

# データベース初期化
DB_PATH = '/mnt/user-data/outputs/linebot_users.db'

def init_database():
    """データベース初期化"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # ユーザーテーブル
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            display_name TEXT,
            min_profit_rate REAL DEFAULT 5.0,
            exclude_used INTEGER DEFAULT 1,
            notification_enabled INTEGER DEFAULT 1,
            created_at TEXT,
            last_active TEXT
        )
    ''')
    
    # ウォッチリストテーブル
    c.execute('''
        CREATE TABLE IF NOT EXISTS watchlist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            jan_code TEXT,
            product_name TEXT,
            added_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (user_id)
        )
    ''')
    
    conn.commit()
    conn.close()

init_database()


# ===============================
# ユーザー管理
# ===============================

def get_or_create_user(user_id: str, display_name: str = ""):
    """ユーザーを取得または作成"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    c.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    user = c.fetchone()
    
    if not user:
        # 新規ユーザー作成
        now = datetime.now().isoformat()
        c.execute('''
            INSERT INTO users (user_id, display_name, created_at, last_active)
            VALUES (?, ?, ?, ?)
        ''', (user_id, display_name, now, now))
        conn.commit()
    else:
        # 最終アクティブ日時更新
        c.execute('UPDATE users SET last_active = ? WHERE user_id = ?',
                  (datetime.now().isoformat(), user_id))
        conn.commit()
    
    c.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
    user = c.fetchone()
    conn.close()
    
    return {
        'user_id': user[0],
        'display_name': user[1],
        'min_profit_rate': user[2],
        'exclude_used': bool(user[3]),
        'notification_enabled': bool(user[4]),
    }


def get_user_watchlist(user_id: str):
    """ユーザーのウォッチリストを取得"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    c.execute('''
        SELECT jan_code, product_name, added_at
        FROM watchlist
        WHERE user_id = ?
        ORDER BY added_at DESC
    ''', (user_id,))
    
    items = c.fetchall()
    conn.close()
    
    return [{'jan_code': item[0], 'product_name': item[1], 'added_at': item[2]} 
            for item in items]


def add_to_watchlist(user_id: str, jan_code: str, product_name: str):
    """ウォッチリストに追加"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # 既に登録済みかチェック
    c.execute('SELECT * FROM watchlist WHERE user_id = ? AND jan_code = ?',
              (user_id, jan_code))
    if c.fetchone():
        conn.close()
        return False  # 既に登録済み
    
    # 追加
    c.execute('''
        INSERT INTO watchlist (user_id, jan_code, product_name, added_at)
        VALUES (?, ?, ?, ?)
    ''', (user_id, jan_code, product_name, datetime.now().isoformat()))
    
    conn.commit()
    conn.close()
    return True


def remove_from_watchlist(user_id: str, jan_code: str):
    """ウォッチリストから削除"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    c.execute('DELETE FROM watchlist WHERE user_id = ? AND jan_code = ?',
              (user_id, jan_code))
    
    deleted = c.rowcount > 0
    conn.commit()
    conn.close()
    
    return deleted


# ===============================
# メッセージ処理
# ===============================

def search_product(jan_code: str, user_config: dict) -> str:
    """商品検索"""
    try:
        # 利益計算
        df = searcher.calculate_profit(
            jan_code,
            enabled_sites=['yahoo', 'rakuten'],
            exclude_used=user_config['exclude_used']
        )
        
        if df.empty:
            return f"❌ JANコード {jan_code} の買取価格が見つかりませんでした。"
        
        # 結果を整形
        result = "📊 利益商品が見つかりました！\n\n"
        
        # 最低利益率でフィルタ
        df['_利益率数値'] = df['利益率'].str.replace('%', '').astype(float)
        df_filtered = df[df['_利益率数値'] >= user_config['min_profit_rate']]
        
        if df_filtered.empty:
            return f"⚠️ 利益率{user_config['min_profit_rate']}%以上の商品が見つかりませんでした。"
        
        # TOP 3を表示
        for i, row in df_filtered.head(3).iterrows():
            result += f"【{row['ECサイト']}】\n"
            result += f"表示価格: {row['表示価格']}\n"
            result += f"総還元率: {row['総還元率']}\n"
            result += f"実質価格: {row['実質価格']}\n"
            result += f"買取価格: {row['買取価格']}\n"
            result += f"💰 利益: {row['利益額']} ({row['利益率']})\n"
            result += f"📦 {row['在庫']} / {row['配送日数']}\n"
            
            if row['キャンペーン']:
                result += f"🎉 {row['キャンペーン']}\n"
            
            result += "\n"
        
        return result.strip()
        
    except Exception as e:
        return f"❌ エラーが発生しました: {str(e)}"


def show_watchlist(user_id: str) -> str:
    """ウォッチリスト表示"""
    items = get_user_watchlist(user_id)
    
    if not items:
        return "📋 ウォッチリストは空です。\n\n商品検索後に「追加」ボタンで登録できます。"
    
    result = f"📋 あなたのウォッチリスト ({len(items)}件)\n\n"
    
    for i, item in enumerate(items[:10], 1):  # 最大10件
        result += f"{i}. {item['product_name'][:30]}\n"
        result += f"   JAN: {item['jan_code']}\n"
        result += f"   登録日: {item['added_at'][:10]}\n\n"
    
    if len(items) > 10:
        result += f"...他{len(items) - 10}件\n"
    
    return result.strip()


def show_ranking() -> str:
    """ランキング表示"""
    try:
        # 買取DBから上位商品を取得
        with open('/mnt/user-data/outputs/buyback_database.json', 'r') as f:
            buyback_db = json.load(f)
        
        # Yahoo!で検索してTOP5を表示
        results = []
        for jan_code in list(buyback_db.keys())[:20]:  # 最初の20件を検索
            try:
                products = searcher.yahoo.search_by_jan(jan_code)
                if not products:
                    continue
                
                best = min(products, key=lambda x: x.effective_price)
                buyback_price = buyback_db[jan_code]
                profit_amount = buyback_price - best.effective_price
                profit_rate = (profit_amount / best.effective_price * 100) if best.effective_price > 0 else 0
                
                if profit_rate >= 100:  # 100%以上のみ
                    results.append({
                        'jan': jan_code,
                        'name': best.product_name[:30],
                        'profit_rate': profit_rate,
                        'profit_amount': profit_amount,
                        'buyback': buyback_price,
                        'cost': best.effective_price
                    })
            except:
                continue
        
        # 利益率順にソート
        results.sort(key=lambda x: x['profit_rate'], reverse=True)
        
        result = "🏆 今日の利益率TOP5\n\n"
        
        for i, item in enumerate(results[:5], 1):
            result += f"{i}. {item['name']}\n"
            result += f"   利益率 {item['profit_rate']:.1f}%\n"
            result += f"   買取¥{item['buyback']:,} / 仕入¥{item['cost']:,}\n\n"
        
        return result.strip()
        
    except Exception as e:
        return f"❌ ランキング取得エラー: {str(e)}"


def show_help() -> str:
    """ヘルプメッセージ"""
    return """🤖 せどり利益スカウター

【基本コマンド】
📦 JANコード入力 - 商品検索
   例: 4902370517392

📋 ウォッチリスト - 一覧表示
🏆 ランキング - TOP5表示
⚙️ 設定 - 利益率などの変更
❓ ヘルプ - このメッセージ

【ウォッチリスト操作】
追加 JANコード - 商品を追加
削除 JANコード - 商品を削除

【設定変更】
利益率 10 - 最低利益率を10%に変更
中古除外 ON/OFF - 中古品フィルター

お困りの際はお気軽にお問い合わせください！"""


# ===============================
# Webhookハンドラー
# ===============================

@app.route("/")
def index():
    """ルートエンドポイント"""
    return "せどり利益スカウター LINE Bot is running!"


@app.route("/callback", methods=['POST'])
def callback():
    """LINE Webhook"""
    signature = request.headers['X-Line-Signature']
    body = request.get_data(as_text=True)
    
    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)
    
    return 'OK'


@handler.add(MessageEvent, message=TextMessage)
def handle_message(event):
    """メッセージイベント処理"""
    user_id = event.source.user_id
    text = event.message.text.strip()
    
    # ユーザー情報取得
    try:
        profile = line_bot_api.get_profile(user_id)
        display_name = profile.display_name
    except:
        display_name = "ユーザー"
    
    user_config = get_or_create_user(user_id, display_name)
    
    # コマンド判定
    reply_text = ""
    
    if text.isdigit() and len(text) in [8, 13]:  # JANコード
        reply_text = search_product(text, user_config)
    
    elif text in ["ウォッチリスト", "watchlist", "リスト"]:
        reply_text = show_watchlist(user_id)
    
    elif text in ["ランキング", "TOP", "トップ"]:
        reply_text = show_ranking()
    
    elif text.startswith("追加 "):
        jan_code = text.replace("追加 ", "").strip()
        if add_to_watchlist(user_id, jan_code, f"商品 {jan_code}"):
            reply_text = f"✅ ウォッチリストに追加しました！\nJAN: {jan_code}"
        else:
            reply_text = "⚠️ 既にウォッチリストに登録済みです。"
    
    elif text.startswith("削除 "):
        jan_code = text.replace("削除 ", "").strip()
        if remove_from_watchlist(user_id, jan_code):
            reply_text = f"✅ ウォッチリストから削除しました。\nJAN: {jan_code}"
        else:
            reply_text = "⚠️ ウォッチリストに該当商品が見つかりません。"
    
    elif text in ["ヘルプ", "help", "使い方", "?"]:
        reply_text = show_help()
    
    elif text in ["設定", "config"]:
        reply_text = f"""⚙️ あなたの設定

最低利益率: {user_config['min_profit_rate']}%
中古品除外: {'ON' if user_config['exclude_used'] else 'OFF'}
通知: {'ON' if user_config['notification_enabled'] else 'OFF'}

変更例:
「利益率 10」- 10%に変更
「中古除外 OFF」- OFFに変更"""
    
    else:
        reply_text = "❓ コマンドが認識できませんでした。\n「ヘルプ」と送信して使い方を確認してください。"
    
    # 返信
    line_bot_api.reply_message(
        event.reply_token,
        TextSendMessage(text=reply_text)
    )


# ===============================
# サーバー起動
# ===============================

if __name__ == "__main__":
    port = int(os.getenv('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
