#!/usr/bin/env python3

import json
import sys
import os
import time
import re
import subprocess

from ytmusicapi import YTMusic
from typing import Optional, Union, Iterator, Dict, List
from collections import namedtuple
from dataclasses import dataclass, field


SongInfo = namedtuple("SongInfo", ["title", "artist", "album"])


def check_and_setup_auth() -> bool:
    """
    認証ファイルが存在するか確認
    存在しなければセットアップを促す
    """
    if os.path.exists("browser.json") or os.path.exists("oauth.json"):
        return True
    
    print("\n" + "=" * 70)
    print("⚠️  YouTube Music 認証ファイルが見つかりません")
    print("=" * 70)
    print("\n以下のコマンドを実行してセットアップしてください:")
    print("\n  python spotify2ytmusic/ytmusic_setup.py\n")
    print("または、GUI起動時に自動セットアップされます。\n")
    
    return False


def get_ytmusic() -> YTMusic:
    """
    Get a YTMusic instance.
    oauth.json (OAuth認証) と browser.json (ブラウザ認証) の両方に対応。
    ytmusicapi 1.x: oauth.jsonにトークンのみ、client_id/secretはcredentials.jsonで管理。
    
    ✅ セッション診断を追加: 初期化直後にAPIテストを実行して、
       セッションが有効かどうかを確認する。
    """
    auth_file = None
    if os.path.exists("oauth.json"):
        auth_file = "oauth.json"
    elif os.path.exists("browser.json"):
        auth_file = "browser.json"
    else:
        print("ERROR: 認証ファイルが見つかりません。")
        print("       以下を実行してください:")
        print("       python spotify2ytmusic/ytmusic_setup.py")
        sys.exit(1)

    try:
        if auth_file == "oauth.json":
            # credentials.json から client_id/secret を読む
            oauth_credentials = None
            if os.path.exists("credentials.json"):
                with open("credentials.json", "r") as f:
                    creds = json.load(f)
                try:
                    from ytmusicapi import OAuthCredentials
                    oauth_credentials = OAuthCredentials(
                        client_id=creds["client_id"],
                        client_secret=creds["client_secret"],
                    )
                except Exception:
                    pass

            if oauth_credentials:
                yt = YTMusic(auth=auth_file, oauth_credentials=oauth_credentials)
            else:
                yt = YTMusic(auth=auth_file)
        else:
            yt = YTMusic(auth_file)

        print(f"YTMusic認証: {auth_file} を使用")
        
        # ✅ セッション診断: すぐにAPIテストして、セッションが有効か確認
        print("セッション検証中...", end=" ")
        try:
            _ = yt.get_library_playlists()  # limit パラメータなし
            print("✅ OK")
        except Exception as e:
            print(f"❌ NG")
            print()
            print("=" * 70)
            print("🚨 YouTube Music APIセッションが無効です")
            print("=" * 70)
            print(f"エラー内容: {e}")
            print()
            print("復旧手順:")
            print("  1. 以下のコマンドを実行してください:")
            print("     python spotify2ytmusic/ytmusic_setup.py")
            print()
            print("  2. Firefoxブラウザで YouTube Music にログインしてください")
            print()
            print("  3. 再度このプログラムを実行してください")
            print("=" * 70)
            sys.exit(1)
        
        return yt

    except json.decoder.JSONDecodeError as e:
        print(f"ERROR: {auth_file} の読み込みに失敗しました: {e}")
        print("       再度ログインしてください。")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: YTMusic認証に失敗しました: {e}")
        sys.exit(1)


def _ytmusic_create_playlist(
    yt: YTMusic, title: str, description: str, privacy_status: str = "PRIVATE"
) -> str:
    """Wrapper on ytmusic.create_playlist

    This wrapper does retries with back-off because sometimes YouTube Music will
    rate limit requests or otherwise fail.

    privacy_status can be: PRIVATE, PUBLIC, or UNLISTED
    """

    def _create(
        yt: YTMusic, title: str, description: str, privacy_status: str
    ) -> Union[str, dict]:
        exception_sleep = 5
        for _ in range(10):
            try:
                """Create a playlist on YTMusic, retrying if it fails."""
                id = yt.create_playlist(
                    title=title, description=description, privacy_status=privacy_status
                )
                return id
            except Exception as e:
                print(
                    f"ERROR: (Retrying create_playlist: {title}) {e} in {exception_sleep} seconds"
                )
                time.sleep(exception_sleep)
                exception_sleep *= 2

        return {
            "s2yt error": 'ERROR: Could not create playlist "{title}" after multiple retries'
        }

    id = _create(yt, title, description, privacy_status)
    #  create_playlist returns a dict if there was an error
    if isinstance(id, dict):
        print(f"ERROR: Failed to create playlist (name: {title}): {id}")
        sys.exit(1)

    time.sleep(1)  # seems to be needed to avoid missing playlist ID error

    return id


def load_playlists_json(filename: str = "playlists.json", encoding: str = "utf-8"):
    """Load the `playlists.json` Spotify playlist file"""
    return json.load(open(filename, "r", encoding=encoding))


def create_playlist(pl_name: str, privacy_status: str = "PRIVATE") -> None:
    """Create a YTMusic playlist

    Args:
        `pl_name` (str): The name of the playlist to create. It should be different to "".

        `privacy_status` (str: PRIVATE, PUBLIC, UNLISTED) The privacy setting of created playlist.
    """
    yt = get_ytmusic()

    id = _ytmusic_create_playlist(
        yt, title=pl_name, description=pl_name, privacy_status=privacy_status
    )
    print(f"Playlist ID: {id}")


def iter_spotify_liked_albums(
    spotify_playlist_file: str = "playlists.json",
    spotify_encoding: str = "utf-8",
) -> Iterator[SongInfo]:
    """Songs from liked albums on Spotify."""
    spotify_pls = load_playlists_json(spotify_playlist_file, spotify_encoding)

    if "albums" not in spotify_pls:
        return None

    for album in [x["album"] for x in spotify_pls["albums"]]:
        for track in album["tracks"]["items"]:
            yield SongInfo(track["name"], track["artists"][0]["name"], album["name"])


def iter_spotify_playlist(
    src_pl_id: Optional[str] = None,
    spotify_playlist_file: str = "playlists.json",
    spotify_encoding: str = "utf-8",
    reverse_playlist: bool = True,
) -> Iterator[SongInfo]:
    """Songs from a specific album ("Liked Songs" if None)

    Args:
        `src_pl_id` (Optional[str], optional): The ID of the source playlist. Defaults to None.
        `spotify_playlist_file` (str, optional): The path to the playlists backup files. Defaults to "playlists.json".
        `spotify_encoding` (str, optional): Characters encoding. Defaults to "utf-8".
        `reverse_playlist` (bool, optional): Is the playlist reversed when loading?  Defaults to True.

    Yields:
        Iterator[SongInfo]: The song's information
    """
    spotify_pls = load_playlists_json(spotify_playlist_file, spotify_encoding)

    def find_spotify_playlist(spotify_pls: Dict, src_pl_id: Union[str, None]) -> Dict:
        """Return the spotify playlist that matches the `src_pl_id`.

        Args:
            `spotify_pls`: The playlist datastrcuture saved by spotify-backup.
            `src_pl_id`: The ID of a playlist to find, or None for the "Liked Songs" playlist.
        """
        for src_pl in spotify_pls["playlists"]:
            if src_pl_id is None and str(src_pl.get("name")) == "Liked Songs":
                return src_pl
            if src_pl_id is not None and str(src_pl.get("id")) == src_pl_id:
                return src_pl
        raise ValueError(f"Could not find Spotify playlist {src_pl_id}")

    src_pl = find_spotify_playlist(spotify_pls, src_pl_id)
    src_pl_name = src_pl["name"]

    print(f"== Spotify Playlist: {src_pl_name}")

    pl_tracks = src_pl["tracks"]
    if reverse_playlist:
        pl_tracks = reversed(pl_tracks)

    for src_track in pl_tracks:
        if src_track["track"] is None:
            print(
                f"WARNING: Spotify track seems to be malformed, Skipping.  Track: {src_track!r}"
            )
            continue

        try:
            src_album_name = src_track["track"]["album"]["name"]
            src_track_artist = src_track["track"]["artists"][0]["name"]
        except TypeError as e:
            print(f"ERROR: Spotify track seems to be malformed.  Track: {src_track!r}")
            raise e
        src_track_name = src_track["track"]["name"]

        yield SongInfo(src_track_name, src_track_artist, src_album_name)


def get_playlist_id_by_name(yt: YTMusic, title: str) -> Optional[str]:
    """Look up a YTMusic playlist ID by name.

    Args:
        `yt` (YTMusic): _description_
        `title` (str): _description_

    Returns:
        Optional[str]: The playlist ID or None if not found.
    """
    #  ytmusicapi seems to run into some situations where it gives a Traceback on listing playlists
    #  https://github.com/sigma67/ytmusicapi/issues/539
    try:
        # ✅ FIX: limit パラメータを削除（HTTP 400の原因）
        # 元: playlists = yt.get_library_playlists(limit=5000)
        playlists = yt.get_library_playlists()
        
        # ✅ 1秒待機してレート制限を回避
        time.sleep(1.0)
    except KeyError as e:
        print("=" * 60)
        print(f"Attempting to look up playlist '{title}' failed with KeyError: {e}")
        print(
            "This is a bug in ytmusicapi that prevents 'copy_all_playlists' from working."
        )
        print(
            "You will need to manually copy playlists using s2yt_list_playlists and s2yt_copy_playlist"
        )
        print(
            "until this bug gets resolved.  Try `pip install --upgrade ytmusicapi` just to verify"
        )
        print("you have the latest version of that library.")
        print("=" * 60)
        raise

    for pl in playlists:
        if pl["title"] == title:
            return pl["playlistId"]

    return None


@dataclass
class ResearchDetails:
    query: Optional[str] = field(default=None)
    songs: Optional[List[Dict]] = field(default=None)
    suggestions: Optional[List[str]] = field(default=None)


def _normalize(s: str) -> str:
    """小文字化・前後の空白除去・括弧内を除去して正規化する"""
    s = re.sub(r"[\[(].*?[])]" , "", s)
    return s.lower().strip()


def lookup_song(
    yt: YTMusic,
    track_name: str,
    artist_name: str,
    album_name: str,
    yt_search_algo: int,
    details: Optional[ResearchDetails] = None,
) -> dict:
    """Look up a song on YTMusic

    Given the Spotify track information, it does a lookup for the album by the same
    artist on YTMusic, then looks at the first 3 hits looking for a track with exactly
    the same name. In the event that it can't find that exact track, it then does
    a search of songs for the track name by the same artist and simply returns the
    first hit.

    Args:
        `yt` (YTMusic)
        `track_name` (str): The name of the researched track
        `artist_name` (str): The name of the researched track's artist
        `album_name` (str): The name of the researched track's album
        `yt_search_algo` (int): 0 for exact matching, 1 for extended matching, 2 for approximate matching
        `details` (ResearchDetails): If specified, more information about the search will be populated.

    Raises:
        ValueError: If no track is found

    Returns:
        dict: The info of the researched song
    """
    # まずアルバム検索で完全一致を試みる（全アルゴリズム共通）
    try:
        # ✅ 1秒待機してレート制限を回避
        time.sleep(1.0)
        albums = yt.search(query=f"{album_name} by {artist_name}", filter="albums")
        for album in albums[:3]:
            try:
                # ✅ 1秒待機
                time.sleep(1.0)
                for track in yt.get_album(album["browseId"])["tracks"]:
                    if track["title"] == track_name:
                        return track
            except Exception as e:
                print(f"Unable to lookup album ({e}), continuing...")
    except Exception as e:
        print(f"Album search failed ({e}), falling back to song search...")

    query = f"{track_name} by {artist_name}"
    if details:
        details.query = query
        try:
            # ✅ 1秒待機
            time.sleep(1.0)
            details.suggestions = yt.get_search_suggestions(query=query)
        except Exception:
            details.suggestions = []

    # ✅ 1秒待機してレート制限を回避
    time.sleep(1.0)
    songs = yt.search(query=query, filter="songs")

    if details:
        details.songs = songs

    if not songs:
        raise ValueError(f"Did not find {track_name} by {artist_name} from {album_name}")

    match yt_search_algo:
        case 0:
            # 最初のヒットをそのまま返す（最も寛容）
            return songs[0]

        case 1:
            # FIX: 元コードは完全一致で厳しすぎたため、大文字小文字無視・部分一致に変更
            norm_track = _normalize(track_name)
            norm_artist = _normalize(artist_name)

            for song in songs:
                song_title = _normalize(song.get("title", ""))
                song_artist = _normalize(song["artists"][0]["name"]) if song.get("artists") else ""
                # タイトルと アーティストが部分一致すればOK
                if (norm_track in song_title or song_title in norm_track) and \
                   (norm_artist in song_artist or song_artist in norm_artist):
                    return song

            # 部分一致でも見つからなければ最初のヒットを返す（algo=0と同じフォールバック）
            print(f"WARNING: Fuzzy match failed for '{track_name}', falling back to first result")
            return songs[0]

        case 2:
            # FIX: song.get("album") で KeyError を回避
            norm_track = _normalize(track_name)
            norm_artist = _normalize(artist_name)
            norm_album = _normalize(album_name)

            for song in songs:
                song_title_norm = _normalize(song.get("title", ""))
                song_album_data = song.get("album") or {}
                song_album_norm = _normalize(song_album_data.get("name", "")) if song_album_data else ""
                song_artist = _normalize(song["artists"][0]["name"]) if song.get("artists") else ""

                title_match = (
                    song_title_norm == norm_track
                    or song_title_norm in norm_track
                    or norm_track in song_title_norm
                )
                artist_match = (
                    norm_artist in song_artist
                    or song_artist in norm_artist
                )
                album_match = (
                    song_album_norm == norm_album
                    or norm_album in song_album_norm
                    or song_album_norm in norm_album
                )

                if title_match and artist_match:
                    if album_match:
                        return song  # アルバムも一致すれば最優先
                    # アルバム一致がなくてもタイトル+アーティストが一致すれば候補として保持
                    # → ループ後に返す
                    best_candidate = song

            # アルバム一致なしでも候補があれば返す
            if 'best_candidate' in dir():
                return best_candidate

            # 見つからなければビデオ検索にフォールバック
            print("Not found in songs, searching videos")
            try:
                # ✅ 1秒待機
                time.sleep(1.0)
                new_songs = yt.search(query=f"{track_name} by {artist_name}", filter="videos")
                for new_song in new_songs:
                    new_song_title = new_song.get("title", "").lower()
                    if norm_track in new_song_title and norm_artist in new_song_title:
                        print("Found a video")
                        return new_song
                    elif norm_track in new_song_title:
                        print("Found a video (title only match)")
                        return new_song
            except Exception as e:
                print(f"Video search failed: {e}")

            raise ValueError(
                f"Did not find {track_name} by {artist_name} from {album_name}"
            )

        case _:
            return songs[0]


def copier(
    src_tracks: Iterator[SongInfo],
    dst_pl_id: Optional[str] = None,
    dry_run: bool = False,
    track_sleep: float = 0.1,
    yt_search_algo: int = 0,
    *,
    yt: Optional[YTMusic] = None,
):
    """
    Copies tracks from a Spotify playlist iterator to a YTMusic playlist.
    """
    if yt is None:
        yt = get_ytmusic()

    if dst_pl_id is not None:
        try:
            yt_pl = yt.get_playlist(playlistId=dst_pl_id)
        except Exception as e:
            print(f"ERROR: Unable to find YTMusic playlist {dst_pl_id}: {e}")
            print(
                "       Make sure the YTMusic playlist ID is correct, it should be something like "
            )
            print("      'PL_DhcdsaJ7echjfdsaJFhdsWUd73HJFca'")
            sys.exit(1)
        print(f"== Youtube Playlist: {yt_pl['title']}")

    tracks_added_set = set()
    duplicate_count = 0
    error_count = 0

    for src_track in src_tracks:
        print(f"Spotify:   {src_track.title} - {src_track.artist} - {src_track.album}")

        try:
            dst_track = lookup_song(
                yt, src_track.title, src_track.artist, src_track.album, yt_search_algo
            )
        except Exception as e:
            print(f"ERROR: Unable to look up song on YTMusic: {e}")
            error_count += 1
            continue

        yt_artist_name = "<Unknown>"
        if "artists" in dst_track and len(dst_track["artists"]) > 0:
            yt_artist_name = dst_track["artists"][0]["name"]
        print(
            f"  Youtube: {dst_track['title']} - {yt_artist_name} - {dst_track.get('album', {}).get('name', '<Unknown>') if isinstance(dst_track.get('album'), dict) else dst_track.get('album', '<Unknown>')}"
        )

        if dst_track["videoId"] in tracks_added_set:
            print("(DUPLICATE, this track has already been added)")
            duplicate_count += 1
        tracks_added_set.add(dst_track["videoId"])

        if not dry_run:
            exception_sleep = 5
            for _ in range(10):
                try:
                    if dst_pl_id is not None:
                        yt.add_playlist_items(
                            playlistId=dst_pl_id,
                            videoIds=[dst_track["videoId"]],
                            duplicates=False,
                        )
                    else:
                        yt.rate_song(dst_track["videoId"], "LIKE")
                    break
                except Exception as e:
                    print(
                        f"ERROR: (Retrying add_playlist_items: {dst_pl_id} {dst_track['videoId']}) {e} in {exception_sleep} seconds"
                    )
                    time.sleep(exception_sleep)
                    exception_sleep *= 2

        if track_sleep:
            time.sleep(track_sleep)

    print()
    print(
        f"Added {len(tracks_added_set)} tracks, encountered {duplicate_count} duplicates, {error_count} errors"
    )


def copy_playlist(
    spotify_playlist_id: str,
    ytmusic_playlist_id: str,
    spotify_playlists_encoding: str = "utf-8",
    dry_run: bool = False,
    track_sleep: float = 0.1,
    yt_search_algo: int = 0,
    reverse_playlist: bool = True,
    privacy_status: str = "PRIVATE",
):
    """
    Copy a Spotify playlist to a YTMusic playlist
    """
    print("Using search algo n°: ", yt_search_algo)
    yt = get_ytmusic()
    pl_name: str = ""

    if ytmusic_playlist_id.startswith("+"):
        pl_name = ytmusic_playlist_id[1:]

        ytmusic_playlist_id = get_playlist_id_by_name(yt, pl_name)
        print(f"Looking up playlist '{pl_name}': id={ytmusic_playlist_id}")

    if ytmusic_playlist_id is None:
        if pl_name == "":
            print("No playlist name or ID provided, creating playlist...")
            spotify_pls: dict = load_playlists_json()
            for pl in spotify_pls["playlists"]:
                if len(pl.keys()) > 3 and pl["id"] == spotify_playlist_id:
                    pl_name = pl["name"]

        ytmusic_playlist_id = _ytmusic_create_playlist(
            yt,
            title=pl_name,
            description=pl_name,
            privacy_status=privacy_status,
        )

        #  create_playlist returns a dict if there was an error
        if isinstance(ytmusic_playlist_id, dict):
            print(f"ERROR: Failed to create playlist: {ytmusic_playlist_id}")
            sys.exit(1)
        print(f"NOTE: Created playlist '{pl_name}' with ID: {ytmusic_playlist_id}")

    copier(
        iter_spotify_playlist(
            spotify_playlist_id,
            spotify_encoding=spotify_playlists_encoding,
            reverse_playlist=reverse_playlist,
        ),
        ytmusic_playlist_id,
        dry_run,
        track_sleep,
        yt_search_algo,
        yt=yt,  # FIX: ytインスタンスを再利用
    )


def copy_all_playlists(
    track_sleep: float = 0.1,
    dry_run: bool = False,
    spotify_playlists_encoding: str = "utf-8",
    yt_search_algo: int = 0,
    reverse_playlist: bool = True,
    privacy_status: str = "PRIVATE",
):
    """
    Copy all Spotify playlists (except Liked Songs) to YTMusic playlists
    """
    spotify_pls = load_playlists_json()
    yt = get_ytmusic()

    for src_pl in spotify_pls["playlists"]:
        if str(src_pl.get("name")) == "Liked Songs":
            continue

        pl_name = src_pl["name"]
        if pl_name == "":
            pl_name = f"Unnamed Spotify Playlist {src_pl['id']}"

        dst_pl_id = get_playlist_id_by_name(yt, pl_name)
        print(f"Looking up playlist '{pl_name}': id={dst_pl_id}")
        if dst_pl_id is None:
            dst_pl_id = _ytmusic_create_playlist(
                yt, title=pl_name, description=pl_name, privacy_status=privacy_status
            )

            #  create_playlist returns a dict if there was an error
            if isinstance(dst_pl_id, dict):
                print(f"ERROR: Failed to create playlist: {dst_pl_id}")
                sys.exit(1)
            print(f"NOTE: Created playlist '{pl_name}' with ID: {dst_pl_id}")

        copier(
            iter_spotify_playlist(
                src_pl["id"],
                spotify_encoding=spotify_playlists_encoding,
                reverse_playlist=reverse_playlist,
            ),
            dst_pl_id,
            dry_run,
            track_sleep,
            yt_search_algo,
            yt=yt,  # FIX: ytインスタンスを再利用（元コードは渡し忘れていた）
        )
        print("\nPlaylist done!\n")

    print("All done!")
