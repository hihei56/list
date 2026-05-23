#!/usr/bin/env python3
"""
YouTube Music 認証セットアップの自動化
ワンコマンドで browser.json を生成・検証

使用方法:
    python spotify2ytmusic/ytmusic_setup.py
"""

import os
import sys
import json
import subprocess
from pathlib import Path


def cleanup_old_auth_files():
    """古い認証ファイルを削除"""
    for f in ["browser.json", "oauth.json", "credentials.json"]:
        if os.path.exists(f):
            os.remove(f)
            print(f"  ✓ {f} を削除")


def setup_browser_auth():
    """ytmusicapi browser コマンドで自動セットアップ"""
    print("\n" + "=" * 70)
    print("🔧 YouTube Music 認証をセットアップします")
    print("=" * 70)
    print("\n📋 手順:")
    print("  1. Firefox ブラウザが起動します")
    print("  2. YouTube Music にログインしてください")
    print("  3. ログイン後、自動的に browser.json が生成されます")
    print("  4. ターミナルに戻ってEnterキーを押してください\n")
    
    try:
        subprocess.run([sys.executable, "-m", "ytmusicapi", "browser"], check=True)
        print("\n✅ browser.json を生成しました")
        return True
    except subprocess.CalledProcessError:
        print("\n❌ セットアップに失敗しました")
        return False
    except Exception as e:
        print(f"\n❌ エラー: {e}")
        return False


def validate_session():
    """セッションが有効か確認"""
    try:
        from ytmusicapi import YTMusic
        
        print("\n🔍 セッションを検証中...", end=" ")
        yt = YTMusic("browser.json")
        playlists = yt.get_library_playlists()
        print(f"✅ OK ({len(playlists)} プレイリスト検出)")
        return True
    except Exception as e:
        print(f"❌ NG")
        print(f"\n❌ エラー: {e}")
        return False


def auto_setup():
    """ワンコマンド自動セットアップ"""
    print("\n" + "=" * 70)
    print("🚀 YouTube Music セットアップ開始")
    print("=" * 70)
    
    # Step 1: 古いファイルをクリーンアップ
    print("\n[1/3] 古い認証ファイルをクリーンアップ中...")
    cleanup_old_auth_files()
    
    # Step 2: 新しい認証を生成
    print("\n[2/3] 認証ファイルを生成中...")
    if not setup_browser_auth():
        return False
    
    # Step 3: セッション検証
    print("\n[3/3] セッションを検証中...")
    if not validate_session():
        return False
    
    print("\n" + "=" * 70)
    print("✅ セットアップ完了！")
    print("=" * 70)
    print("\n次のコマンドで GUI を起動できます:")
    print("  python -m spotify2ytmusic gui\n")
    
    return True


if __name__ == "__main__":
    success = auto_setup()
    sys.exit(0 if success else 1)
