#!/usr/bin/env python3
"""Strict 5-sample MacCMS source verifier for TVLine (search -> detail -> m3u8 + ffprobe)."""

from __future__ import annotations

import hashlib
import json
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

SAMPLES = ["泰坦尼克号", "千与千寻", "庆余年", "西游记", "海贼王"]
EXCLUDE_PATTERN = re.compile(r"电影解说|影视解说|解说|预告片|花絮|影视剪辑|电影解读")
NSFW_SOURCE_PATTERN = re.compile(
    r"丝袜|杏吧|爱坤联盟|香奶儿|淫水机|美少女|大奶子|黄色|色猫|白嫖|搜av|老色逼|番号|小鸡|玉兔|玉女|"
    r"森林资源|ck资源|155资源|滴滴资源|桃花资源|番茄资源|黄av|百花资源|大地|色|av|福利|伦理|无码|情色|里番|成人",
    re.I,
)
NSFW_DOMAIN_PATTERN = re.compile(
    r"(siwazyw|xingba|jkunzy|gdlsp|xrbsp|msnii|apidanaizi|hsckzy|semaozy|kxgav|souavzy|apilsbzy|"
    r"fhapi|xiaojizy|apiyutu|slapibf|ckzy|155api|ddapi|thzy|fqzy|pgxdy|bhziyuan|dadiapi)",
    re.I,
)
NSFW_CONTENT_PATTERN = re.compile(
    r"同人|无圣光|里番|肉番|三级|伦理|福利姬|萝莉|丝袜|人妻|熟女|偷拍|自拍|乱伦|性生活|巨乳|无码|有码|av女优|成人动漫",
    re.I,
)

# Normalized clean station display names mapped by upstream host keyword
STATION_BRANDS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"dyttz|dyttzy", re.I), "电影天堂"),
    (re.compile(r"ffzy|feifan", re.I), "非凡影视"),
    (re.compile(r"hongniuzy", re.I), "红牛资源"),
    (re.compile(r"360zy", re.I), "360资源"),
    (re.compile(r"guangsuapi", re.I), "光速资源"),
    (re.compile(r"hhzyapi|haohuazy", re.I), "豪华资源"),
    (re.compile(r"huyaapi", re.I), "虎牙资源"),
    (re.compile(r"jyzyapi|jinyingzy", re.I), "金鹰资源"),
    (re.compile(r"zuidapi|zuidazy", re.I), "最大资源"),
    (re.compile(r"mdzyapi|moduapi", re.I), "魔都资源"),
    (re.compile(r"taopianapi", re.I), "淘片资源"),
    (re.compile(r"ukuapi", re.I), "U酷资源"),
    (re.compile(r"apibdzy", re.I), "百度资源"),
    (re.compile(r"lziapi|lzizy|lzcaiji", re.I), "量子资源"),
    (re.compile(r"bfzyapi", re.I), "暴风资源"),
    (re.compile(r"jszyapi", re.I), "极速资源"),
    (re.compile(r"ikunzyapi", re.I), "爱坤资源"),
    (re.compile(r"suoniapi", re.I), "索尼资源"),
    (re.compile(r"wujinapi", re.I), "无尽资源"),
    (re.compile(r"wolongzy", re.I), "卧龙资源"),
    (re.compile(r"rycjapi", re.I), "如意资源"),
    (re.compile(r"subocaiji", re.I), "速播资源"),
    (re.compile(r"dbzy", re.I), "豆瓣资源"),
    (re.compile(r"maotaizy", re.I), "茅台资源"),
    (re.compile(r"mozhuazy", re.I), "魔爪资源"),
    (re.compile(r"xinlangapi", re.I), "新浪资源"),
    (re.compile(r"feisuzy", re.I), "飞速资源"),
    (re.compile(r"sdzyapi", re.I), "闪电资源"),
    (re.compile(r"niuniuzy", re.I), "牛牛资源"),
    (re.compile(r"heimuer", re.I), "黑木耳资源"),
    (re.compile(r"wwzy", re.I), "旺旺资源"),
    (re.compile(r"apiyhzy|yhzy", re.I), "樱花资源"),
    (re.compile(r"tiankongapi", re.I), "天空资源"),
    (re.compile(r"yayazy", re.I), "鸭鸭资源"),
    (re.compile(r"kuaikan-api", re.I), "快看资源"),
    (re.compile(r"1080zyku", re.I), "1080资源"),
    (re.compile(r"hwba\.live", re.I), "华为吧资源"),
    (re.compile(r"yzzy-api", re.I), "优质资源"),
    (re.compile(r"maoyanapi", re.I), "猫眼资源"),
    (re.compile(r"ddmf\.net", re.I), "蛋蛋魔法"),
    (re.compile(r"bahaotv", re.I), "八号影视"),
]

# Extra community mainstream candidates to probe alongside the existing TVLine entries
EXTRA_CANDIDATES: list[dict[str, Any]] = [
    {"id": "comm_dytt_https", "name": "电影天堂", "url": "https://dyttzyw.com/api.php/provide/vod", "format": "maccms-json", "origins": ["YYDS678/uzVideo-extensions"]},
    {"id": "comm_dytt_caiji", "name": "电影天堂采集", "url": "https://caiji.dyttzyapi.com/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_modu_cc", "name": "魔都资源", "url": "https://caiji.moduapi.cc/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_uku_api", "name": "U酷资源", "url": "https://api.ukuapi.com/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_zuidazy_me", "name": "最大资源", "url": "https://www.zuidazy.me/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_tiankong", "name": "天空资源", "url": "https://api.tiankongapi.com/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_yaya", "name": "鸭鸭资源", "url": "https://cj.yayazy.net/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_kuaikan", "name": "快看资源", "url": "https://api.kuaikan-api.com/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_1080zyku", "name": "1080资源", "url": "https://api.1080zyku.com/inc/apijson.php", "format": "maccms-json", "origins": []},
    {"id": "comm_hwba", "name": "华为吧资源", "url": "https://cj.hwba.live/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "env_0", "name": "360资源", "url": "https://360zyzz.com/api.php/provide/vod", "format": "maccms-json", "origins": ["ZxxXinI/tvbox", "hd9211/Tvbox1"]},
    {"id": "comm_maoyan", "name": "猫眼资源", "url": "https://api.maoyanapi.top/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_lzcaiji", "name": "量子资源", "url": "https://cj.lzcaiji.com/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_wolong_cc", "name": "卧龙资源", "url": "https://collect.wolongzy.cc/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_wolong_api", "name": "卧龙资源", "url": "https://api.wolongzy.cc/api.php/provide/vod", "format": "maccms-json", "origins": []},
    {"id": "comm_jinying_https", "name": "金鹰资源", "url": "https://jinyingzy.com/api.php/provide/vod", "format": "maccms-json", "origins": ["ZxxXinI/tvbox"]},
    {"id": "comm_subo_new", "name": "速播资源", "url": "https://subocaiji.com/api.php/provide/vod", "format": "maccms-json", "origins": ["hd9211/Tvbox1"]},
]

# Well-known mainstream sites to preserve in gray even if currently unreachable
MAINSTREAM_GRAY_DOMAINS = re.compile(
    r"(lziapi|lzizy|lzcaiji|bfzyapi|jszyapi|ikunzyapi|suoniapi|wujinapi|wolongzy|rycjapi|"
    r"subocaiji|dbzy|maotaizy|mozhuazy|xinlangapi|feisuzy|sdzyapi|niuniuzy|heimuer|wwzy|"
    r"apiyhzy|apibdzy|ffzy5|cj\.ffzyapi|yzzy-api|tiankongapi|yayazy|kuaikan-api|1080zyku|hwba\.live|maoyanapi)",
    re.I,
)

# Strict SSL context matching Android 9 HttpURLConnection behavior (no CERT_NONE bypass!)
STRICT_SSL = ssl.create_default_context()
UA = "Mozilla/5.0 (Linux; Android 9; MiTV) AppleWebKit/537.36 QiLeTV-Verifier/1.0"


def clean_title(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def brand_name(raw_name: str, url: str) -> str:
    for pat, label in STATION_BRANDS:
        if pat.search(url):
            return label
    cleaned = re.sub(r"[🍀🐂🕹️🦚🦁🐯🥗🛰️🐉🥑🌸🎏⚡\[\]【】┃]+", "", raw_name or "").strip()
    cleaned = re.sub(r"(采集·ok线路1|资源网采集接口地址|资源采集网采集接口|资源站采集接口|采集接口地址|采集接口|（公开CMS探测）|·1号VIP源)", "", cleaned).strip()
    return cleaned or raw_name or urllib.parse.urlparse(url).hostname or "未命名"


def http_get(url: str, timeout: float = 6.0, max_bytes: int = 2 * 1024 * 1024) -> tuple[int, str, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "application/json, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=STRICT_SSL) as resp:
        data = resp.read(max_bytes)
        text = data.decode("utf-8", "replace").lstrip("\ufeff")
        return resp.status, resp.geturl(), text


def classify_error(err: Exception) -> str:
    if isinstance(err, urllib.error.HTTPError):
        return f"HTTP {err.code}"
    if isinstance(err, urllib.error.URLError):
        r = err.reason
        if isinstance(r, ssl.SSLCertVerificationError) or "certificate verify failed" in str(r).lower():
            return "TLS证书校验失败"
        if isinstance(r, ssl.SSLError) or "ssl" in str(r).lower() or "eof" in str(r).lower():
            return "DNS污染或TLS阻断"
        if isinstance(r, socket.timeout) or "timed out" in str(r).lower():
            return "请求超时"
        if isinstance(r, socket.gaierror):
            return "域名解析失败"
        return "网络请求失败"
    if isinstance(err, (socket.timeout, TimeoutError)):
        return "请求超时"
    if "RemoteDisconnected" in type(err).__name__:
        return "远端直接断连"
    return type(err).__name__


def parse_xml_rows(body: str) -> list[dict[str, str]]:
    root = ET.fromstring(body)
    rows: list[dict[str, str]] = []
    for vid in root.findall(".//video"):
        row: dict[str, str] = {}
        mapping = {
            "id": "vod_id",
            "name": "vod_name",
            "pic": "vod_pic",
            "type": "type_name",
            "year": "vod_year",
            "area": "vod_area",
            "note": "vod_remarks",
            "lang": "vod_lang",
            "vod_play_url": "vod_play_url",
            "play_url": "vod_play_url",
        }
        for k, target in mapping.items():
            el = vid.find(k)
            if el is not None and el.text:
                row[target] = el.text.strip()
        dds = [dd.text.strip() for dd in vid.findall(".//dl/dd") if dd.text and dd.text.strip()]
        if dds:
            row["vod_play_url"] = "$$$".join(dds)
        if row.get("vod_id") and row.get("vod_name"):
            rows.append(row)
    return rows


def extract_episodes(raw: str, base_url: str) -> list[str]:
    if not raw:
        return []
    fallback: list[str] = []
    for group in raw.split("$$$"):
        urls: list[str] = []
        has_media = False
        for ep in group.split("#"):
            idx = ep.find("$")
            cand = ep[idx + 1 :].strip()
            if not (cand.startswith("https://") or cand.startswith("http://") or cand.startswith("//")):
                continue
            full = urllib.parse.urljoin(base_url, cand)
            urls.append(full)
            if re.search(r"\.(?:m3u8|mp4)(?:[?#].*)?$", full, re.I):
                has_media = True
        if has_media and urls:
            return urls
        if not fallback and urls:
            fallback = urls
    return fallback


def is_title_match(sample: str, item: dict[str, Any]) -> bool:
    name = str(item.get("vod_name") or "")
    tname = str(item.get("type_name") or "")
    rem = str(item.get("vod_remarks") or "")
    combined = f"{name} {tname} {rem}"
    if EXCLUDE_PATTERN.search(combined) or NSFW_CONTENT_PATTERN.search(combined):
        return False
    cs = clean_title(sample)
    cn = clean_title(name)
    if not cn:
        return False
    # Exact or close prefix match (e.g. "泰坦尼克号", "庆余年第一季", "海贼王剧场版" only if exact/prefix; reject unrelated "夏日乡村")
    if cn == cs or cn.startswith(cs):
        return True
    # Allow "新版庆余年" / "泰坦尼克号3D" etc only when core chars closely wrap sample and length isn't wildly polluted
    if cs in cn and len(cn) <= len(cs) + 8:
        return True
    return False


def check_m3u8_and_ffprobe(play_url: str) -> tuple[bool, str]:
    target = play_url
    if re.search(r"\.m3u8(?:[?#].*)?$", play_url, re.I):
        try:
            _, final_u, text = http_get(play_url, timeout=6.0, max_bytes=1024 * 1024)
        except Exception as e:
            return False, f"m3u8拉取失败({classify_error(e)})"
        if "#EXTM3U" not in text[:200]:
            return False, "m3u8响应非EXTM3U"
        # Follow master playlist first variant if present
        lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        if "#EXT-X-STREAM-INF" in text and lines:
            target = urllib.parse.urljoin(final_u, lines[0])
            try:
                _, final_u, text2 = http_get(target, timeout=6.0, max_bytes=1024 * 1024)
            except Exception as e:
                return False, f"子m3u8拉取失败({classify_error(e)})"
            if "#EXTM3U" not in text2[:200]:
                return False, "子m3u8响应非EXTM3U"
    # Verify real decodable audio+video streams via ffprobe
    cmd = [
        "/opt/homebrew/bin/ffprobe",
        "-v", "error",
        "-rw_timeout", "8000000",
        "-analyzeduration", "3000000",
        "-probesize", "1000000",
        "-show_entries", "stream=codec_type,codec_name",
        "-of", "json",
        target,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=14)
    except subprocess.TimeoutExpired:
        return False, "ffprobe超时"
    if proc.returncode != 0:
        err_line = (proc.stderr or "").strip().splitlines()[-1:] or ["ffprobe失败"]
        return False, f"ffprobe失败({err_line[0][:40]})"
    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return False, "ffprobe输出非JSON"
    types = {s.get("codec_type") for s in info.get("streams", [])}
    codecs = [f"{s.get('codec_type')}:{s.get('codec_name')}" for s in info.get("streams", [])]
    if "video" in types and "audio" in types:
        return True, "+".join(codecs[:2])
    if "video" in types:
        return True, "+".join(codecs[:1]) + "(仅视频流)"
    return False, f"ffprobe无视频流({codecs})"


def verify_source(src: dict[str, Any]) -> dict[str, Any]:
    url = src["url"]
    fmt = src["format"]
    base = url.split("?")[0]
    passed = 0
    nsfw_hit = False
    reasons: list[str] = []
    latencies: list[int] = []
    fingerprints: list[str] = []
    play_hosts: list[str] = []
    codec_info = ""

    for sample in SAMPLES:
        if fmt == "maccms-xml":
            sq = f"{base}?ac=list&at=xml&wd={urllib.parse.quote(sample)}&pg=1"
        else:
            sq = f"{base}?ac=videolist&wd={urllib.parse.quote(sample)}&pg=1"
        t0 = time.time()
        try:
            _, _, body = http_get(sq, timeout=6.0)
        except Exception as e:
            reasons.append(classify_error(e))
            continue
        latencies.append(int((time.time() - t0) * 1000))

        # Parse search results
        rows: list[dict[str, Any]] = []
        stripped = body.lstrip()
        if fmt == "maccms-json":
            if not stripped.startswith("{"):
                if "暂不支持搜索" in stripped:
                    reasons.append("站方关闭搜索")
                elif "<html" in stripped[:300].lower() or "<!doctype" in stripped[:300].lower():
                    reasons.append("站点返回校验页或网页")
                else:
                    reasons.append("响应非JSON")
                continue
            try:
                payload = json.loads(stripped)
                rows = payload.get("list") or []
            except Exception:
                reasons.append("JSON解析失败")
                continue
        else:
            if "<rss" not in stripped[:500].lower():
                reasons.append("响应非MacCMS XML")
                continue
            try:
                rows = parse_xml_rows(stripped)
            except Exception:
                reasons.append("XML解析失败")
                continue

        # Detect hidden NSFW site by scanning returned rows
        for r in rows[:10]:
            text = f"{r.get('vod_name','')} {r.get('type_name','')}"
            if NSFW_CONTENT_PATTERN.search(text):
                nsfw_hit = True
                break
        if nsfw_hit:
            reasons.append("包含成人内容已剔除")
            break

        matches = [r for r in rows if r.get("vod_id") and is_title_match(sample, r)]
        if not matches:
            reasons.append("未匹配到正片")
            continue

        # Prefer exact title match
        matches.sort(key=lambda r: (0 if clean_title(str(r.get("vod_name"))) == clean_title(sample) else 1))
        chosen = matches[0]
        vod_id = str(chosen["vod_id"])
        fingerprints.append(f"{sample}:{vod_id}")

        # Phase 2: Detail lookup
        if fmt == "maccms-xml":
            dq = f"{base}?ac=detail&at=xml&ids={urllib.parse.quote(vod_id)}"
        else:
            dq = f"{base}?ac=videolist&ids={urllib.parse.quote(vod_id)}"
        try:
            _, _, dbody = http_get(dq, timeout=6.0)
        except Exception as e:
            reasons.append(f"详情{classify_error(e)}")
            continue

        drows: list[dict[str, Any]] = []
        dstrip = dbody.lstrip()
        try:
            if fmt == "maccms-json" and dstrip.startswith("{"):
                drows = (json.loads(dstrip).get("list") or [])
            elif fmt == "maccms-xml" and "<rss" in dstrip[:500].lower():
                drows = parse_xml_rows(dstrip)
        except Exception:
            reasons.append("详情解析失败")
            continue

        target_row = next((r for r in drows if str(r.get("vod_id")) == vod_id), None)
        if not target_row:
            reasons.append("详情未返回对应影片")
            continue

        eps = extract_episodes(str(target_row.get("vod_play_url") or ""), base)
        if not eps:
            reasons.append("详情无直连m3u8/mp4")
            continue

        play_url = eps[0]
        ph = urllib.parse.urlparse(play_url).hostname or ""
        if ph:
            play_hosts.append(ph)

        # Phase 3: Real m3u8 + ffprobe decode verification
        ok_stream, stream_msg = check_m3u8_and_ffprobe(play_url)
        if ok_stream:
            passed += 1
            if not codec_info:
                codec_info = stream_msg
        else:
            reasons.append(stream_msg)

    now_iso = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    total = len(SAMPLES)
    ratio = passed / total
    status = "green" if ratio >= 0.9 else "yellow" if ratio >= 0.6 else "red" if passed > 0 else "gray"
    uniq_reasons = list(dict.fromkeys(reasons))
    if passed == total:
        note = f"电脑测试 {passed}/{total}：5样本搜索、详情及ffprobe({codec_info})全部通过，待电视确认"
    elif passed > 0:
        note = f"电脑测试 {passed}/{total}：部分通过({codec_info})，失败项：{'、'.join(uniq_reasons[:2])}"
    else:
        note = f"电脑测试 0/{total}：{'、'.join(uniq_reasons[:2]) or '全部样本失败'}"

    return {
        "src": src,
        "nsfw": nsfw_hit,
        "passed": passed,
        "total": total,
        "status": status,
        "checkedAt": now_iso,
        "note": note,
        "avg_ms": int(sum(latencies) / len(latencies)) if latencies else 99999,
        "fingerprints": fingerprints,
        "play_hosts": play_hosts,
    }


def main() -> None:
    asset_path = Path("/Users/jirentian/Documents/GitHub/QiLeTV-Pro-Plus/assets/tvline.json")
    out_repo = Path("/Users/jirentian/Documents/GitHub/TVLine")
    with asset_path.open(encoding="utf-8") as f:
        old_catalog = json.load(f)

    # Filter out obvious non-MacCMS, blind dead probes, and adult sites before network probing
    candidates: list[dict[str, Any]] = []
    seen_ep: set[str] = set()

    def maybe_add(item: dict[str, Any], force_json_clean: bool = False) -> None:
        u = item["url"].strip()
        fmt = item["format"]
        if u.lower().endswith((".m3u", ".m3u8", ".txt")):
            return
        if NSFW_SOURCE_PATTERN.search(item.get("name", "")) or NSFW_DOMAIN_PATTERN.search(u):
            return
        if fmt == "maccms-json" and "/at/xml" in u.lower():
            return
        if "公开CMS探测" in item.get("name", ""):
            # Only keep if it had already shown signs of life before (status != gray) or is reachable mainstream
            if item.get("status") == "gray" and not MAINSTREAM_GRAY_DOMAINS.search(u):
                return
        # Ensure query complies with TVLine check (none or ac=list only)
        parsed = urllib.parse.urlparse(u)
        if parsed.query and parsed.query != "ac=list":
            return
        if force_json_clean:
            u = u.split("?")[0]
        key = f"{fmt}:{u.rstrip('/')}"
        if key in seen_ep:
            return
        seen_ep.add(key)
        candidates.append({
            "id": item["id"],
            "name": item["name"],
            "url": u,
            "format": fmt,
            "origins": item.get("origins", []),
            "was_status": item.get("status", "gray"),
        })

    for s in old_catalog["sources"]:
        maybe_add(s)
        # Also test HTTPS upgrade for existing active HTTP sources (preserving id later if HTTPS wins)
        if s.get("status") in ("green", "yellow", "red") and s["url"].startswith("http://"):
            https_item = dict(s)
            https_item["id"] = f"https_upg_{s['id']}"
            https_item["url"] = "https://" + s["url"][len("http://"):]
            https_item["origins"] = s.get("origins", [])
            maybe_add(https_item)

    for s in EXTRA_CANDIDATES:
        maybe_add(s)

    print(f"Filtered candidates to test (5 samples + ffprobe each): {len(candidates)}", flush=True)

    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(verify_source, candidates))

    # Filter out dynamic NSFW discoveries
    clean_results = [r for r in results if not r["nsfw"]]
    nsfw_dropped = len(results) - len(clean_results)
    print(f"Dynamic NSFW dropped: {nsfw_dropped}", flush=True)

    # Deduplicate active sources by upstream station (brand + fingerprint / host)
    active_raw = [r for r in clean_results if r["passed"] > 0]
    active_raw.sort(
        key=lambda r: (
            -r["passed"],
            0 if r["src"]["format"] == "maccms-json" else 1,
            0 if r["src"]["url"].startswith("https://") else 1,
            0 if "?" not in r["src"]["url"] and "/from/" not in r["src"]["url"] else 1,
            r["avg_ms"],
        )
    )

    final_active: list[dict[str, Any]] = []
    seen_brands: dict[str, dict[str, Any]] = {}
    seen_fp: set[str] = set()
    for r in active_raw:
        s = r["src"]
        brand = brand_name(s["name"], s["url"])
        # Check same upstream by brand or identical (sample:vod_id + play_host)
        fp_key = "|".join(sorted(r["fingerprints"][:2])) + "::" + ",".join(sorted(set(r["play_hosts"][:2])))
        if brand in seen_brands:
            continue
        if len(r["fingerprints"]) >= 2 and fp_key in seen_fp:
            continue
        seen_brands[brand] = r
        if len(r["fingerprints"]) >= 2:
            seen_fp.add(fp_key)

        # Preserve original ID if upgrading HTTP->HTTPS of same host
        eid = s["id"]
        if eid.startswith("https_upg_"):
            eid = eid[len("https_upg_"):]
        entry = {
            "id": eid,
            "name": brand,
            "url": s["url"],
            "format": s["format"],
            "status": r["status"],
            "passed": r["passed"],
            "total": r["total"],
            "checkedAt": r["checkedAt"],
            "note": r["note"],
            "origins": s["origins"],
        }
        final_active.append(entry)

    # Preserve canonical gray mainstream sites (deduped by brand) for future recheck
    gray_raw = [r for r in clean_results if r["passed"] == 0 and MAINSTREAM_GRAY_DOMAINS.search(r["src"]["url"])]
    gray_raw.sort(
        key=lambda r: (
            0 if r["src"]["format"] == "maccms-json" else 1,
            0 if r["src"]["url"].startswith("https://") else 1,
            0 if "/from/" not in r["src"]["url"] and "?" not in r["src"]["url"] else 1,
            0 if r["src"]["id"].startswith("env_") else 1,
        )
    )
    final_gray: list[dict[str, Any]] = []
    used_ids = {e["id"] for e in final_active}
    for r in gray_raw:
        s = r["src"]
        brand = brand_name(s["name"], s["url"])
        if brand in seen_brands:
            continue
        eid = s["id"]
        if eid.startswith("https_upg_"):
            eid = eid[len("https_upg_"):]
        if eid in used_ids:
            continue
        seen_brands[brand] = r
        used_ids.add(eid)
        final_gray.append({
            "id": eid,
            "name": brand,
            "url": s["url"],
            "format": s["format"],
            "status": "gray",
            "passed": 0,
            "total": r["total"],
            "checkedAt": r["checkedAt"],
            "note": r["note"],
            "origins": s["origins"],
        })

    catalog_out = {
        "schemaVersion": 1,
        "lastFullCheckAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "sources": final_active + final_gray,
    }
    sources_path = out_repo / "sources.json"
    with sources_path.open("w", encoding="utf-8") as f:
        json.dump(catalog_out, f, ensure_ascii=False, indent=2)
        f.write("\n")

    # Save raw verbose report into scratch or stdout summary
    print(f"\n=== FINAL CATALOG SUMMARY: active={len(final_active)}, gray={len(final_gray)}, total={len(catalog_out['sources'])} ===")
    for e in final_active:
        print(f"  [{e['status']:6s}] {e['passed']}/{e['total']} | {e['id']:22s} | {e['name']:10s} | {e['url']} | {e['note']}")
    print(f"\n=== GRAY MAINSTREAM ({len(final_gray)}) ===")
    for e in final_gray:
        print(f"  [gray  ] 0/{e['total']} | {e['id']:22s} | {e['name']:10s} | {e['url']} | {e['note']}")


if __name__ == "__main__":
    main()
