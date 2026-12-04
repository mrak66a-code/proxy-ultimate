#!/usr/bin/env python3
from __future__ import annotations
import argparse, asyncio, csv, json, logging, os, random, re, signal, socket, ssl, struct, sys, time, urllib.parse, xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from enum import Enum
from functools import wraps, partial
from ipaddress import ip_address, IPv4Address
from pathlib import Path
from typing import Any, Callable, Coroutine, Dict, List, Optional, Set, Tuple, Union, Awaitable, Iterator

if sys.platform == "win32":
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except AttributeError:
        try:
            import asyncio.proactor_events as _pe
            _orig = _pe._ProactorBasePipeTransport._call_connection_lost
            def _safe(self_t, exc):
                try: _orig(self_t, exc)
                except (ConnectionResetError, ConnectionAbortedError, OSError): pass
            _pe._ProactorBasePipeTransport._call_connection_lost = _safe
        except Exception: pass

HAS_RICH = False
try:
    import rich; HAS_RICH = True
except ImportError: pass

_Console = _Table = _Panel = _Layout = _Live = _Columns = _Text = _box = None
if HAS_RICH:
    try:
        from rich.console import Console as _Console
        from rich.table import Table as _Table
        from rich.panel import Panel as _Panel
        from rich.layout import Layout as _Layout
        from rich.live import Live as _Live
        from rich.columns import Columns as _Columns
        from rich.text import Text as _Text
        from rich import box as _box
    except ImportError: HAS_RICH = False

_Progress = _SpinnerCol = _BarCol = _TextCol = _TimeCol = _ETACol = None
if HAS_RICH:
    try:
        from rich.progress import Progress as _Progress, SpinnerColumn as _SpinnerCol, BarColumn as _BarCol, TextColumn as _TextCol, TimeElapsedColumn as _TimeCol
    except ImportError: pass

if HAS_RICH:
    for _name in ("ETAColumn", "RenderableColumn", "TimeRemainingColumn"):
        try:
            _mod = __import__("rich.progress", fromlist=[_name])
            _ETACol = getattr(_mod, _name); break
        except (ImportError, AttributeError): continue

if HAS_RICH and _Console:
    Console=_Console; Table=_Table; Panel=_Panel; Layout=_Layout; Live=_Live; Columns=_Columns; Text=_Text; box=_box
    Progress=_Progress; SpinnerColumn=_SpinnerCol; BarColumn=_BarCol; TextColumn=_TextCol; TimeElapsedColumn=_TimeCol; ETAColumn=_ETACol
else:
    class _Stub:
        def __init__(self,*a,**kw): pass
        def __getattr__(self,n): return _Stub()
        def __call__(self,*a,**kw): return _Stub()
        def __iter__(self): return iter([])
        def __bool__(self): return False
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def __await__(self):
            async def _f(): return _Stub()
            return _f().__await__()
        def append(self,*a): pass
        def add_row(self,*a): pass
        def add_column(self,*a,**kw): pass
        def print(self,*a,**kw): pass
        def start(self): pass
        def stop(self): pass
        def update(self,*a): pass
        def add_task(self,*a,**kw): return 0
    Console=Table=Panel=Layout=Live=Columns=Text=_Stub
    Progress=SpinnerColumn=BarColumn=TextColumn=TimeElapsedColumn=_Stub
    ETAColumn=None
    box=type("box",(),{"ROUNDED":None,"SIMPLE":None,"HEAVY":None,"DOUBLE":None})()

try:
    import aiohttp; HAS_AIOHTTP = True
except ImportError: HAS_AIOHTTP = False

try:
    import aiosqlite; HAS_AIOSQLITE = True
except ImportError: HAS_AIOSQLITE = False

try:
    from aiohttp import web as _aiohttp_web; HAS_AIOHTTP_WEB = True
except (ImportError, AttributeError): HAS_AIOHTTP_WEB = False


class ProxyType(Enum):
    HTTP="http"; HTTPS="https"; SOCKS4="socks4"; SOCKS5="socks5"; ALL="all"

class AnonymityLevel(Enum):
    TRANSPARENT="transparent"; ANONYMOUS="anonymous"; ELITE="elite"; UNKNOWN="unknown"

class ProxyStatus(Enum):
    VALID="valid"; INVALID="invalid"; AUTH_REQUIRED="auth_required"; TIMEOUT="timeout"; BLOCKED="blocked"; UNCHECKED="unchecked"


@dataclass
class Proxy:
    ip:str="0.0.0.0"; port:int=0; protocol:ProxyType=ProxyType.HTTP
    status:ProxyStatus=ProxyStatus.UNCHECKED; anonymity:AnonymityLevel=AnonymityLevel.UNKNOWN
    response_time_ms:int=0; country:str=""; country_code:str=""; city:str=""; isp:str=""
    last_checked:datetime=field(default_factory=lambda:datetime.now(timezone.utc))
    uptime_percent:float=0.0; times_tested:int=0; consecutive_success:int=0
    auth_required:bool=False; auth_username:Optional[str]=None; auth_password:Optional[str]=None
    source_url:str=""; metadata:Dict[str,Any]=field(default_factory=dict)

    @property
    def address(self)->str: return f"{self.ip}:{self.port}"

    @property
    def url(self)->str:
        s=self.protocol.value
        if self.auth_username and self.auth_password: return f"{s}://{self.auth_username}:{self.auth_password}@{self.ip}:{self.port}"
        return f"{s}://{self.ip}:{self.port}"

    @property
    def unique_key(self)->str: return f"{self.protocol.value}:{self.ip}:{self.port}"

    @property
    def needs_geoip(self)->bool: return self.is_valid and not self.country_code

    @property
    def is_valid(self)->bool: return self.status == ProxyStatus.VALID

    @property
    def is_auth(self)->bool: return self.status == ProxyStatus.AUTH_REQUIRED

    @property
    def is_alive(self)->bool: return self.status in (ProxyStatus.VALID, ProxyStatus.AUTH_REQUIRED)

    def to_dict(self)->Dict[str,Any]:
        d=asdict(self); d["protocol"]=self.protocol.value; d["status"]=self.status.value
        d["anonymity"]=self.anonymity.value; d["last_checked"]=self.last_checked.isoformat(); return d

    @classmethod
    def from_dict(cls,d:Dict[str,Any])->Proxy:
        d=d.copy()
        for key,enum_cls in [("protocol",ProxyType),("status",ProxyStatus),("anonymity",AnonymityLevel)]:
            if key in d and isinstance(d[key],str): d[key]=enum_cls(d[key])
        if "last_checked" in d and isinstance(d["last_checked"],str):
            try: d["last_checked"]=datetime.fromisoformat(d["last_checked"])
            except (ValueError,TypeError): d["last_checked"]=datetime.now(timezone.utc)
        if "metadata" in d and isinstance(d["metadata"],str):
            try: d["metadata"]=json.loads(d["metadata"])
            except (json.JSONDecodeError,TypeError): d["metadata"]={}
        d["auth_required"]=bool(d.get("auth_required",0))
        return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


SOURCES_GITHUB_RAW = [
    ("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/ShiftyTR/Proxy-List/master/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/hookzof/socks5_list/master/proxy.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/TheKingOfDuck/fuzzPs/blob/master/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-https.txt",ProxyType.HTTPS),
    ("https://raw.githubusercontent.com/mertguvencli/http-proxy-list/main/proxy-list/data.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/mmpx12/proxy-list/master/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/mmpx12/proxy-list/master/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/prxchk/proxy-list/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/prxchk/proxy-list/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/prxchk/proxy-list/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/mucoski/proxy-list/main/proxy-list/data.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTPS_RAW.txt",ProxyType.HTTPS),
    ("https://raw.githubusercontent.com/saschazesiger/Free-Proxies/master/proxies/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/saschazesiger/Free-Proxies/master/proxies/https.txt",ProxyType.HTTPS),
    ("https://raw.githubusercontent.com/saschazesiger/Free-Proxies/master/proxies/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/saschazesiger/Free-Proxies/master/proxies/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/TheSpeedX/SOCKS-List/master/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/TheSpeedX/SOCKS-List/master/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/ErcinDedeworken/iPProxy/main/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/jamesonWebDesign/proxy-list/master/proxy-list-raw.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/ALILSHERZAD/ProxyScraper/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/ALILSHERZAD/ProxyScraper/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/ALILSHERZAD/ProxyScraper/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/mikaelz/elite-proxies/master/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/FlatLander/Proxy-Scraper/main/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-advanced.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/all.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/https/data.txt",ProxyType.HTTPS),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks4/data.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/socks5/data.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-required.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/k0d3us/proxy-scraper/main/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/zloi-user/hideip.me/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/zloi-user/hideip.me/main/https.txt",ProxyType.HTTPS),
    ("https://raw.githubusercontent.com/zloi-user/hideip.me/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/zloi-user/hideip.me/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/sunny9577/proxy-scraper/master/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies.txt",ProxyType.HTTP),
]

SOURCES_API_TEXT = [
    ("https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=10000&country=all&ssl=all&anonymity=all",ProxyType.HTTP),
    ("https://api.proxyscrape.com/v2/?request=getproxies&protocol=socks4&timeout=10000&country=all&ssl=all&anonymity=all",ProxyType.SOCKS4),
    ("https://api.proxyscrape.com/v2/?request=getproxies&protocol=socks5&timeout=10000&country=all&ssl=all&anonymity=all",ProxyType.SOCKS5),
    ("https://api.proxyscrape.com/v2/?request=getproxies&protocol=http&timeout=10000&country=all&ssl=all&anonymity=elite",ProxyType.HTTP),
    ("https://api.proxyscrape.com/v2/?request=getproxies&protocol=socks4&timeout=10000&country=all&ssl=all&anonymity=elite",ProxyType.SOCKS4),
    ("https://api.proxyscrape.com/v2/?request=getproxies&protocol=socks5&timeout=10000&country=all&ssl=all&anonymity=elite",ProxyType.SOCKS5),
    ("https://www.proxy-list.download/api/v1/get?type=http",ProxyType.HTTP),
    ("https://www.proxy-list.download/api/v1/get?type=https",ProxyType.HTTPS),
    ("https://www.proxy-list.download/api/v1/get?type=socks4",ProxyType.SOCKS4),
    ("https://www.proxy-list.download/api/v1/get?type=socks5",ProxyType.SOCKS5),
    ("https://pubproxy.com/api/proxy?limit=100&format=txt&type=http",ProxyType.HTTP),
    ("https://pubproxy.com/api/proxy?limit=100&format=txt&type=socks5",ProxyType.SOCKS5),
    ("https://pubproxy.com/api/proxy?limit=100&format=txt&type=https",ProxyType.HTTPS),
    ("https://proxyspace.pro/http?type=plain",ProxyType.HTTP),
    ("https://proxyspace.pro/https?type=plain",ProxyType.HTTPS),
    ("https://proxyspace.pro/socks4?type=plain",ProxyType.SOCKS4),
    ("https://proxyspace.pro/socks5?type=plain",ProxyType.SOCKS5),
    ("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=10000&country=all&ssl=all&anonymity=all",ProxyType.HTTP),
    ("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks4&timeout=10000&country=all&ssl=all&anonymity=all",ProxyType.SOCKS4),
    ("https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5&timeout=10000&country=all&ssl=all&anonymity=all",ProxyType.SOCKS5),
    ("https://foxtools.ru/Public/ProxyList?format=txt&type=http",ProxyType.HTTP),
    ("https://foxtools.ru/Public/ProxyList?format=txt&type=socks5",ProxyType.SOCKS5),
    ("https://www.proxyscan.io/download?type=http",ProxyType.HTTP),
    ("https://www.proxyscan.io/download?type=socks4",ProxyType.SOCKS4),
    ("https://www.proxyscan.io/download?type=socks5",ProxyType.SOCKS5),
]

SOURCES_HTML = [
    ("https://free-proxy-list.net",ProxyType.HTTP),
    ("https://www.sslproxies.org",ProxyType.HTTPS),
    ("https://us-proxy.org",ProxyType.HTTP),
    ("https://socks-proxy.net",ProxyType.SOCKS5),
    ("https://www.geonode.com/free-proxy-list",ProxyType.HTTP),
    ("https://hidemy.name/en/proxy-list/",ProxyType.HTTP),
    ("https://proxyscrape.com/table",ProxyType.HTTP),
    ("https://proxyscrape.com/table/?type=http",ProxyType.HTTP),
    ("https://proxyscrape.com/table/?type=socks4",ProxyType.SOCKS4),
    ("https://proxyscrape.com/table/?type=socks5",ProxyType.SOCKS5),
    ("https://www.proxy-listen.de/Proxyliste/",ProxyType.HTTP),
    ("https://proxy-list.org/english/index.htm",ProxyType.HTTP),
    ("https://www.socks-proxy.net",ProxyType.SOCKS5),
    ("https://proxyspace.pro/http",ProxyType.HTTP),
    ("https://proxyspace.pro/https",ProxyType.HTTPS),
    ("https://proxyspace.pro/socks4",ProxyType.SOCKS4),
    ("https://proxyspace.pro/socks5",ProxyType.SOCKS5),
    ("https://www.my-proxy.com/free-proxy-list.html",ProxyType.HTTP),
    ("https://www.proxytool.org/",ProxyType.HTTP),
    ("https://www.proxydocker.com/en/",ProxyType.HTTP),
]

SOURCES_JSON = [
    ("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc",ProxyType.HTTP),
    ("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&filterBy=elite",ProxyType.HTTP),
    ("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=socks5",ProxyType.SOCKS5),
    ("https://proxylist.geonode.com/api/proxy-list?limit=500&page=1&sort_by=lastChecked&sort_type=desc&protocols=socks4",ProxyType.SOCKS4),
    ("https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc",ProxyType.HTTP),
    ("https://proxylist.geonode.com/api/proxy-list?limit=500&page=2&sort_by=lastChecked&sort_type=desc&protocols=socks5",ProxyType.SOCKS5),
    ("https://freeproxy.world/api/?limit=100&anonymity=all&country=all&type=all&ssl=all",ProxyType.HTTP),
    ("https://gimmeproxy.com/api/getProxy?count=100&maxCheckTime=10",ProxyType.HTTP),
    ("https://api.opentrack.org/api/proxy/list?type=http&limit=100",ProxyType.HTTP),
]

def _build_pubproxy_pages()->List[Tuple[str,ProxyType]]:
    u=[]
    for page in range(1,6):
        for proto in [ProxyType.HTTP,ProxyType.HTTPS,ProxyType.SOCKS5]:
            u.append((f"https://pubproxy.com/api/proxy?limit=20&format=txt&type={proto.value}&page={page}",proto))
    return u

PASTEBIN_SEARCH_TERMS=["proxy","socks5","http_proxy","socks4","free proxy"]

SOURCES_EXTRA_RAW = [
    ("https://raw.githubusercontent.com/FLAVOR0000/proxy-list/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/FLAVOR0000/proxy-list/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/FLAVOR0000/proxy-list/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/devproxies/dev-proxies/main/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/Mxcrv/proxy-list/main/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/karosoy/proxy-list/main/proxy-list/data.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/AlexTrushkovsky/NoSQLMap/master/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/BaumannZone/Free-Proxy-List/master/proxies_list.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/andrewazores/Free-Proxy-List/master/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/SHABAN-HACKER/proxy-list/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/SHABAN-HACKER/proxy-list/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/SHABAN-HACKER/proxy-list/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/tinfins0/proxy-list/master/proxies.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/m3x31/proxy-list/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/m3x31/proxy-list/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/m3x31/proxy-list/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/rly0nheart/odin-proxies/main/proxies/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/rly0nheart/odin-proxies/main/proxies/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/rly0nheart/odin-proxies/main/proxies/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/rly0nheart/odin-proxies/main/proxies/https.txt",ProxyType.HTTPS),
    ("https://raw.githubusercontent.com/Nohaven/proxy-list/main/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/Nohaven/proxy-list/main/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/Nohaven/proxy-list/main/socks5.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/jetkai/proxy-list/main/online-proxies/txt/proxies-anonymous.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/roosterkid/openproxylist/main/HTTP_RAW.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS4_RAW.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/roosterkid/openproxylist/main/SOCKS5_RAW.txt",ProxyType.SOCKS5),
    ("https://raw.githubusercontent.com/mertguvencli/http-proxy-list/main/proxy-list/data.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies_unchecked/http.txt",ProxyType.HTTP),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies_unchecked/socks4.txt",ProxyType.SOCKS4),
    ("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies_unchecked/socks5.txt",ProxyType.SOCKS5),
]

TEST_URLS_HTTP=[
    "http://httpbin.org/ip","http://ip-api.com/json","http://www.google.com",
    "http://httpbin.org/status/200","http://example.com","http://checkip.amazonaws.com",
]
TEST_URLS_HTTPS=[
    "https://httpbin.org/ip","https://www.google.com","https://example.com",
    "https://checkip.amazonaws.com","https://httpbin.org/status/200",
]

USER_AGENTS=[
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.127 Safari/537.36 OPR/111.0.0.0",
]

def count_total_sources()->int:
    return len(SOURCES_GITHUB_RAW)+len(SOURCES_API_TEXT)+len(SOURCES_HTML)+len(SOURCES_JSON)+len(_build_pubproxy_pages())+len(SOURCES_EXTRA_RAW)+len(PASTEBIN_SEARCH_TERMS)+4


class ProxyParser:
    def __init__(self,timeout:float=15.0,max_concurrent:int=50):
        self.timeout=timeout; self.max_concurrent=max_concurrent
        self._session:Optional[aiohttp.ClientSession]=None; self._sem=asyncio.Semaphore(max_concurrent)

    async def _get_session(self)->aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            conn=aiohttp.TCPConnector(limit=self.max_concurrent,ssl=False,force_close=True)
            tout=aiohttp.ClientTimeout(total=self.timeout,connect=10,sock_read=10)
            self._session=aiohttp.ClientSession(connector=conn,timeout=tout,headers={"User-Agent":random.choice(USER_AGENTS)})
        return self._session

    async def close(self):
        if self._session and not self._session.closed: await self._session.close()

    async def _fetch_text(self,url:str)->Optional[str]:
        session=await self._get_session()
        try:
            async with self._sem:
                async with session.get(url,allow_redirects=True,ssl=False) as r:
                    if r.status==200: return await r.text(errors="replace")
        except Exception: pass
        return None

    @staticmethod
    def normalize(raw:str,default:ProxyType=ProxyType.HTTP)->Optional[Tuple[str,int,ProxyType]]:
        raw=raw.strip()
        if not raw or raw.startswith("#") or raw.startswith("//") or len(raw)<7: return None
        raw=re.sub(r"\s+","",raw); proto=default
        for prefix,pt in [("http://",ProxyType.HTTP),("https://",ProxyType.HTTPS),("socks4://",ProxyType.SOCKS4),("socks5://",ProxyType.SOCKS5)]:
            if raw.lower().startswith(prefix): proto=pt; raw=raw[len(prefix):]; break
        if "@" in raw: raw=raw.rsplit("@",1)[-1]
        m=re.match(r"^(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}):(\d{1,5})$",raw)
        if m and 1<=int(m.group(2))<=65535: return(m.group(1),int(m.group(2)),proto)
        m=re.match(r"^(\[[\da-fA-F:]+\]):(\d{1,5})$",raw)
        if m and 1<=int(m.group(2))<=65535: return(m.group(1),int(m.group(2)),proto)
        return None

    async def _parse_text_url(self,url:str,proto:ProxyType)->List[Tuple[str,int,ProxyType]]:
        text=await self._fetch_text(url)
        if not text: return []
        return [p for line in text.splitlines() if (p:=self.normalize(line,proto))]

    async def _parse_html_table(self,url:str,proto:ProxyType)->List[Tuple[str,int,ProxyType]]:
        text=await self._fetch_text(url)
        if not text: return []
        out=[]
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>",text,re.DOTALL|re.IGNORECASE):
            for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",row,re.DOTALL|re.IGNORECASE):
                clean=re.sub(r"<[^>]+>","",cell).strip(); p=self.normalize(clean,proto)
                if p: out.append(p); break
        return out

    async def _parse_json_api(self,url:str,proto:ProxyType)->List[Tuple[str,int,ProxyType]]:
        text=await self._fetch_text(url)
        if not text: return []
        try: data=json.loads(text)
        except (json.JSONDecodeError,TypeError): return []
        items=data.get("data",[])
        if isinstance(data,list): items=data
        return [(item.get("ip",""),int(item.get("port",0)),proto) for item in items if item.get("ip") and item.get("port")]

    async def _parse_spys_one(self)->List[Tuple[str,int,ProxyType]]:
        text=await self._fetch_text("https://spys.one/en/socks-proxy-list/")
        if not text: return []
        out=[]
        for m in re.finditer(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}).*?(\d{2,5})",text):
            try:
                port=int(m.group(2))
                if 1<=port<=65535: out.append((m.group(1),port,ProxyType.SOCKS5))
            except ValueError: continue
        return out

    async def _parse_hidemy_name(self)->List[Tuple[str,int,ProxyType]]:
        text=await self._fetch_text("https://hidemy.name/en/proxy-list/?type=h&start=0#list")
        if not text: return []
        out=[]
        for row in re.findall(r"<tr>(.*?)</tr>",text,re.DOTALL):
            cells=re.findall(r"<td[^>]*>(.*?)</td>",row,re.DOTALL)
            if len(cells)>=2:
                ip_r=re.sub(r"<[^>]+>","",cells[0]).strip(); port_r=re.sub(r"<[^>]+>","",cells[1]).strip()
                p=self.normalize(f"{ip_r}:{port_r}",ProxyType.HTTP)
                if p: out.append(p)
        return out

    async def _parse_gimmeproxy(self)->List[Tuple[str,int,ProxyType]]:
        out=[]
        for _ in range(3):
            text=await self._fetch_text("https://gimmeproxy.com/api/getProxy?maxCheckTime=10&protocol=http")
            if not text: continue
            try:
                d=json.loads(text); ip=d.get("ip",""); port=d.get("port",0)
                if ip and port: out.append((ip,int(port),ProxyType.HTTP))
            except (json.JSONDecodeError,TypeError): continue
        return out

    async def _parse_pastebin(self)->List[Tuple[str,int,ProxyType]]:
        out=[]
        for term in PASTEBIN_SEARCH_TERMS:
            text=await self._fetch_text(f"https://pastebin.com/search?q={urllib.parse.quote(term)}&expiry=1W")
            if not text: continue
            for link in re.findall(r'href="(/raw/[^"]+)"',text)[:5]:
                out.extend(await self._parse_text_url(f"https://pastebin.com{link}",ProxyType.HTTP))
        return out

    async def _parse_premium(self)->List[Tuple[str,int,ProxyType]]:
        out=[]
        for env_key,base_url,extract_fn in [("OXYLABS_KEY","https://data.oxylabs.io/v1/proxies",lambda d:d.get("data",[])),("BRIGHTDATA_KEY","https://brightdata.com/api/zone/routers",lambda d:d.get("zones",[]))]:
            key=os.environ.get(env_key)
            if not key: continue
            text=await self._fetch_text(f"{base_url}?token={key}")
            if not text: continue
            try:
                d=json.loads(text)
                for item in extract_fn(d):
                    ip=item.get("ip",""); port=item.get("port",0)
                    if ip and port: out.append((ip,int(port),ProxyType.HTTP))
            except (json.JSONDecodeError,TypeError): continue
        return out

    async def collect_all(self,limit:int=0)->List[Tuple[str,int,ProxyType]]:
        tasks:List[Awaitable]=[]
        for url,proto in SOURCES_GITHUB_RAW: tasks.append(self._parse_text_url(url,proto))
        for url,proto in SOURCES_API_TEXT: tasks.append(self._parse_text_url(url,proto))
        for url,proto in SOURCES_HTML: tasks.append(self._parse_html_table(url,proto))
        for url,proto in SOURCES_JSON: tasks.append(self._parse_json_api(url,proto))
        for url,proto in _build_pubproxy_pages(): tasks.append(self._parse_text_url(url,proto))
        for url,proto in SOURCES_EXTRA_RAW: tasks.append(self._parse_text_url(url,proto))
        tasks.extend([self._parse_spys_one(),self._parse_hidemy_name(),self._parse_gimmeproxy(),self._parse_pastebin(),self._parse_premium()])
        if limit>0 and limit<len(tasks):
            for coro in tasks[limit:]: coro.close()
            tasks=tasks[:limit]
        results=await asyncio.gather(*tasks,return_exceptions=True)
        out:List[Tuple[str,int,ProxyType]]=[]
        for r in results:
            if isinstance(r,list): out.extend(r)
        return out


class ProxyChecker:
    def __init__(self,timeout:float=10.0,max_concurrent:int=200,deep_check:bool=False,geoip:bool=False):
        self.timeout=timeout; self.max_concurrent=max_concurrent
        self.deep_check=deep_check; self.geoip_enabled=geoip
        self.test_urls_http=TEST_URLS_HTTP; self.test_urls_https=TEST_URLS_HTTPS; self._sem=asyncio.Semaphore(max_concurrent)
        self._session:Optional[aiohttp.ClientSession]=None
        self._stats={"total":0,"valid":0,"invalid":0,"timeout":0,"auth":0}

    async def _get_session(self)->aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            conn=aiohttp.TCPConnector(limit=self.max_concurrent,ssl=False,force_close=True)
            tout=aiohttp.ClientTimeout(total=self.timeout+5)
            self._session=aiohttp.ClientSession(connector=conn,timeout=tout)
        return self._session

    async def close(self):
        if self._session and not self._session.closed: await self._session.close()

    def get_stats(self)->Dict[str,int]: return dict(self._stats)

    async def _tcp_connect(self,ip:str,port:int,timeout:Optional[float]=None)->bool:
        try:
            _,w=await asyncio.wait_for(asyncio.open_connection(ip,port,family=socket.AF_INET),timeout=timeout or self.timeout)
            w.close()
            try: await w.wait_closed()
            except (ConnectionResetError,ConnectionAbortedError,OSError): pass
            return True
        except (asyncio.TimeoutError,ConnectionResetError,ConnectionAbortedError,OSError): return False
        except Exception: return False

    def _proxy_url(self,proxy:Proxy)->str:
        scheme="http"
        if proxy.protocol in (ProxyType.SOCKS4,ProxyType.SOCKS5): scheme=proxy.protocol.value
        if proxy.auth_username and proxy.auth_password: return f"{scheme}://{proxy.auth_username}:{proxy.auth_password}@{proxy.ip}:{proxy.port}"
        return f"{scheme}://{proxy.ip}:{proxy.port}"

    async def _check_http(self,proxy:Proxy)->ProxyStatus:
        session=await self._get_session(); purl=self._proxy_url(proxy); t0=time.monotonic()
        for test_url in self.test_urls_http:
            try:
                async with self._sem:
                    async with session.get(test_url,proxy=purl,timeout=aiohttp.ClientTimeout(total=self.timeout,connect=self.timeout*0.6,sock_read=self.timeout*0.4),ssl=False,allow_redirects=True) as r:
                        proxy.response_time_ms=int((time.monotonic()-t0)*1000)
                        body_preview=""
                        try: body_preview=(await r.read())[:200].decode(errors="replace")
                        except Exception: pass
                        if r.status in (407,401): return ProxyStatus.AUTH_REQUIRED
                        if r.status in (200,201,202,203,204,301,302,303,304,307,308): return ProxyStatus.VALID
                        if r.status==403:
                            if "cloudflare" in body_preview.lower() or r.headers.get("Server","").lower().startswith("cloudflare"):
                                return ProxyStatus.VALID
                            return ProxyStatus.BLOCKED
                        if 400<=r.status<500 and r.status not in (407,401): continue
                        if r.status>=500: continue
            except asyncio.TimeoutError: proxy.response_time_ms=int((time.monotonic()-t0)*1000); continue
            except (aiohttp.ClientProxyConnectionError,aiohttp.ClientConnectorError,aiohttp.ClientHttpProxyError,ConnectionResetError):
                proxy.response_time_ms=int((time.monotonic()-t0)*1000); continue
            except Exception: continue
        return ProxyStatus.TIMEOUT if proxy.response_time_ms>0 else ProxyStatus.INVALID

    async def _check_socks(self,proxy:Proxy)->ProxyStatus:
        t0=time.monotonic()
        try:
            reader,writer=await asyncio.wait_for(asyncio.open_connection(proxy.ip,proxy.port,family=socket.AF_INET),timeout=min(self.timeout,15))
            socks_ver=0x05 if proxy.protocol==ProxyType.SOCKS5 else 0x04
            if socks_ver==0x05:
                writer.write(b"\x05\x01\x00")
            else:
                writer.write(b"\x04\x01"+socket.inet_aton(proxy.ip)+struct.pack(">H",80))
            await asyncio.wait_for(writer.drain(),timeout=5)
            data=await asyncio.wait_for(reader.read(8),timeout=5)
            writer.close()
            try: await writer.wait_closed()
            except Exception: pass
            proxy.response_time_ms=int((time.monotonic()-t0)*1000)
            if socks_ver==0x05 and len(data)>=2 and data[0]==0x05 and data[1]==0x00: return ProxyStatus.VALID
            if socks_ver==0x04 and len(data)>=2 and data[1]==0x5A: return ProxyStatus.VALID
            if socks_ver==0x05 and len(data)>=2 and data[0]==0x05 and data[1]!=0xFF: return ProxyStatus.VALID
            return ProxyStatus.INVALID
        except Exception:
            proxy.response_time_ms=int((time.monotonic()-t0)*1000)
            return ProxyStatus.INVALID

    async def _check_anonymity(self,proxy:Proxy)->AnonymityLevel:
        session=await self._get_session(); purl=self._proxy_url(proxy)
        try:
            async with self._sem:
                async with session.get("https://httpbin.org/headers",proxy=purl,timeout=aiohttp.ClientTimeout(total=self.timeout),ssl=False) as r:
                    if r.status==200:
                        d=await r.json(); h=d.get("headers",{})
                        via=h.get("Via","").lower(); xff=h.get("X-Forwarded-For","").lower(); xri=h.get("X-Real-Ip","").lower()
                        if not via and not xff and not xri: return AnonymityLevel.ELITE
                        if xff or xri: return AnonymityLevel.TRANSPARENT
                        return AnonymityLevel.ANONYMOUS
        except Exception: pass
        return AnonymityLevel.UNKNOWN

    _log=logging.getLogger("proxy_ultimate.geoip")

    async def _geoip_single(self,session,aiohttp,aiohttp_module,ip:str)->Optional[Tuple[str,str,str,str]]:
        for api_url,parse_fn in [
            (f"http://ip-api.com/json/{ip}?fields=status,country,countryCode,city,isp",lambda d:(d.get("country",""),d.get("countryCode",""),d.get("city",""),d.get("isp","")) if d.get("status")=="success" else None),
            (f"https://ipwho.is/{ip}",lambda d:(d.get("country","") or "",(d.get("country_code","") or d.get("region","")).upper(),d.get("city","") or "",d.get("connection",{}).get("isp","") or d.get("isp","") or "") if d.get("success",False) else None),
            (f"http://ipwhois.app/json/{ip}?fields=country,country_code,city,isp",lambda d:(d.get("country","") or "",(d.get("country_code","") or "").upper(),d.get("city","") or "",d.get("isp","") or "") if d.get("success",False) else None),
        ]:
            try:
                async with session.get(api_url,timeout=aiohttp_module.ClientTimeout(total=8),ssl=False) as r:
                    if r.status==429: continue
                    if r.status!=200: continue
                    d=await r.json()
                    parsed=parse_fn(d)
                    if parsed and parsed[1]: return parsed
            except Exception: continue
        return None

    async def _geoip_batch_ipapi(self,ips:List[str],callback:Optional[Callable[[int,int],Any]]=None)->Dict[str,Tuple[str,str,str,str]]:
        result:Dict[str,Tuple[str,str,str,str]]={}; batch_size=50; total=len(ips)
        if not total: return result
        self._log.info("ip-api.com/batch: %d unique IPs, batch_size=%d",total,batch_size)
        conn=aiohttp.TCPConnector(limit=2,ssl=False,force_close=True)
        tout=aiohttp.ClientTimeout(total=30,connect=15,sock_read=15)
        async with aiohttp.ClientSession(connector=conn,timeout=tout) as session:
            rate_window_start=time.monotonic(); req_in_window=0; max_req_per_min=28; min_interval=2.2
            batch_idx=0; api_blocked=False; consecutive_429=0
            for i in range(0,total,batch_size):
                chunk=ips[i:i+batch_size]
                if not chunk: continue
                if api_blocked: break
                now=time.monotonic()
                elapsed_in_window=now-rate_window_start
                if elapsed_in_window>=60: rate_window_start=now; req_in_window=0
                if req_in_window>=max_req_per_min:
                    wait=60-elapsed_in_window+0.5
                    self._log.info("Rate limit: %d/%d, waiting %.1fs",req_in_window,max_req_per_min,wait)
                    if callback: callback(min(i,total),total)
                    await asyncio.sleep(wait); rate_window_start=time.monotonic(); req_in_window=0
                resolved=False; last_error=""
                for attempt in range(5):
                    if api_blocked: break
                    try:
                        payload=[{"query":ip,"fields":"status,country,countryCode,city,isp"} for ip in chunk]
                        async with session.post("http://ip-api.com/batch",json=payload,timeout=aiohttp.ClientTimeout(total=30)) as r:
                            req_in_window+=1
                            if r.status==429:
                                consecutive_429+=1; last_error="429 rate-limited"
                                self._log.warning("429 at batch %d (attempt %d, consecutive_429=%d)",batch_idx,attempt,consecutive_429)
                                if consecutive_429>=3:
                                    self._log.warning("ip-api.com blocked, waiting 65s cooldown")
                                    if callback: callback(min(i,total),total)
                                    await asyncio.sleep(65); consecutive_429=0; rate_window_start=time.monotonic(); req_in_window=0
                                else:
                                    await asyncio.sleep(5)
                                continue
                            if r.status!=200:
                                last_error=f"HTTP {r.status}"; await asyncio.sleep(2); continue
                            data=await r.json()
                            if isinstance(data,dict):
                                last_error=f"API error: {data}"; await asyncio.sleep(3); continue
                            if isinstance(data,list):
                                batch_ok=0
                                for j,d in enumerate(data):
                                    if isinstance(d,dict) and d.get("status")=="success" and j<len(chunk):
                                        cc=d.get("countryCode","")
                                        if cc:
                                            result[chunk[j]]=(d.get("country",""),cc,d.get("city",""),d.get("isp",""))
                                            batch_ok+=1
                                resolved=True; consecutive_429=0
                                if batch_ok<len(chunk): self._log.debug("Batch %d: %d/%d resolved",batch_idx,batch_ok,len(chunk))
                                break
                    except asyncio.TimeoutError:
                        last_error="timeout"; await asyncio.sleep(3)
                    except Exception as e:
                        last_error=str(e); await asyncio.sleep(2)
                if not resolved: self._log.warning("Batch %d failed after 5 attempts (%s)",batch_idx,last_error)
                batch_idx+=1
                if callback: callback(min(i+len(chunk),total),total)
                remaining=total-(i+batch_size)
                if remaining>0 and not api_blocked:
                    await asyncio.sleep(min_interval)
        self._log.info("ip-api.com/batch done: %d/%d IPs resolved",len(result),total)
        return result

    async def _geoip_single_ipapi(self,ips:List[str],callback:Optional[Callable[[int,int],Any]]=None)->Dict[str,Tuple[str,str,str,str]]:
        result:Dict[str,Tuple[str,str,str,str]]={}; total=len(ips)
        if not total: return result
        self._log.info("ip-api.com/single: %d IPs to lookup",total)
        conn=aiohttp.TCPConnector(limit=5,ssl=False,force_close=True)
        tout=aiohttp.ClientTimeout(total=10,connect=5,sock_read=5)
        async with aiohttp.ClientSession(connector=conn,timeout=tout) as session:
            sem=asyncio.Semaphore(4); done=0; window_start=time.monotonic(); req_count=0
            async def _lookup(ip):
                nonlocal done,req_count
                try:
                    async with sem:
                        now=time.monotonic()
                        if now-window_start>=60: window_start=now; req_count=0
                        if req_count>=40:
                            wait=60-(now-window_start)+0.5
                            await asyncio.sleep(wait); window_start=time.monotonic(); req_count=0
                        for attempt in range(2):
                            try:
                                req_count+=1
                                async with session.get(f"http://ip-api.com/json/{ip}?fields=status,country,countryCode,city,isp",timeout=aiohttp.ClientTimeout(total=8)) as r:
                                    if r.status==429:
                                        await asyncio.sleep(65); continue
                                    if r.status==200:
                                        d=await r.json()
                                        if d.get("status")=="success" and d.get("countryCode"):
                                            result[ip]=(d.get("country",""),d.get("countryCode",""),d.get("city",""),d.get("isp","")); break
                            except Exception: pass
                            await asyncio.sleep(1.5)
                except Exception: pass
                finally:
                    done+=1
                    if callback: callback(done,total)
            tasks=[asyncio.create_task(_lookup(ip)) for ip in ips]
            if tasks: await asyncio.gather(*tasks,return_exceptions=True)
        self._log.info("ip-api.com/single done: %d/%d IPs resolved",len(result),total)
        return result

    async def _geoip_fallback_ipwhois(self,ips:List[str],callback:Optional[Callable[[int,int],Any]]=None)->Dict[str,Tuple[str,str,str,str]]:
        result:Dict[str,Tuple[str,str,str,str]]={}; total=len(ips)
        if not total: return result
        self._log.info("ipwho.is fallback: %d IPs to lookup",total)
        conn=aiohttp.TCPConnector(limit=8,ssl=False,force_close=True)
        tout=aiohttp.ClientTimeout(total=12,connect=6,sock_read=6)
        async with aiohttp.ClientSession(connector=conn,timeout=tout,headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}) as session:
            sem=asyncio.Semaphore(6); done=0
            async def _lookup(ip):
                nonlocal done
                try:
                    async with sem:
                        for api_url,parse_fn in [
                            (f"https://ipwho.is/{ip}",lambda d:(d.get("country","") or "",(d.get("country_code","") or "").upper(),d.get("city","") or "",d.get("connection",{}).get("isp","") or d.get("isp","") or "") if d.get("success",False) else None),
                            (f"http://ipwhois.app/json/{ip}?fields=country,country_code,city,isp",lambda d:(d.get("country","") or "",(d.get("country_code","") or "").upper(),d.get("city","") or "",d.get("isp","") or "") if d.get("success",False) else None),
                        ]:
                            for attempt in range(2):
                                try:
                                    async with session.get(api_url,timeout=aiohttp.ClientTimeout(total=10)) as r:
                                        if r.status==429: await asyncio.sleep(3); continue
                                        if r.status!=200: continue
                                        d=await r.json()
                                        parsed=parse_fn(d)
                                        if parsed and parsed[1]: result[ip]=parsed; return
                                except Exception: pass
                                await asyncio.sleep(0.5)
                except Exception: pass
                finally:
                    done+=1
                    if callback: callback(done,total)
            chunk_size=50
            for ci in range(0,total,chunk_size):
                tasks=[asyncio.create_task(_lookup(ip)) for ip in ips[ci:ci+chunk_size]]
                if tasks:
                    await asyncio.gather(*tasks,return_exceptions=True)
                    if ci+chunk_size<total: await asyncio.sleep(2)
        self._log.info("ipwho.is fallback done: %d/%d IPs resolved",len(result),total)
        return result

    async def geoip_enrich(self,proxies:List[Proxy],callback:Optional[Callable[[int,int],Any]]=None)->int:
        need=[p for p in proxies if p.needs_geoip]
        if not need: return 0
        unique_ips=list(dict.fromkeys(p.ip for p in need))
        total_unique=len(unique_ips)
        self._log.info("GeoIP enrichment: %d proxies, %d unique IPs",len(need),total_unique)
        enriched=0
        if not unique_ips: return 0
        if callback: callback(0,total_unique)
        self._log.info("Stage 1/3: ip-api.com/batch (%d IPs)",total_unique)
        batch_results=await self._geoip_batch_ipapi(unique_ips,callback=callback)
        missed=[ip for ip in unique_ips if ip not in batch_results]
        self._log.info("Stage 1 done: %d resolved, %d missed",len(batch_results),len(missed))
        single_results={}
        if missed:
            self._log.info("Stage 2/3: ip-api.com/single (%d IPs)",len(missed))
            single_results=await self._geoip_single_ipapi(missed,callback=callback)
            still_missed=[ip for ip in missed if ip not in single_results]
            self._log.info("Stage 2 done: %d resolved, %d still missed",len(single_results),len(still_missed))
        still_missed=[ip for ip in unique_ips if ip not in batch_results and ip not in single_results]
        fallback_results={}
        if still_missed:
            self._log.info("Stage 3/3: ipwho.is fallback (%d IPs)",len(still_missed))
            fallback_results=await self._geoip_fallback_ipwhois(still_missed,callback=callback)
            self._log.info("Stage 3 done: %d resolved",len(fallback_results))
        all_results={**batch_results,**single_results,**fallback_results}
        final_missed=[ip for ip in unique_ips if ip not in all_results]
        if final_missed:
            self._log.warning("GeoIP: %d/%d IPs could not be resolved",len(final_missed),total_unique)
            for ip in final_missed[:5]: self._log.debug("Unresolved: %s",ip)
            if len(final_missed)>5: self._log.debug("... and %d more",len(final_missed)-5)
        for p in proxies:
            if not p.needs_geoip: continue
            if p.ip in all_results:
                country,cc,city,isp=all_results[p.ip]
                p.country=country; p.country_code=cc; p.city=city; p.isp=isp; enriched+=1
        self._log.info("GeoIP enrichment complete: %d proxies enriched (%d unique IPs resolved)",enriched,len(all_results))
        return enriched

    async def validate(self,proxy:Proxy)->Proxy:
        self._stats["total"]+=1
        if proxy.protocol in (ProxyType.SOCKS4,ProxyType.SOCKS5): status=await self._check_socks(proxy)
        else: status=await self._check_http(proxy)
        proxy.status=status
        if status==ProxyStatus.VALID:
            self._stats["valid"]+=1; proxy.times_tested+=1; proxy.consecutive_success+=1
            if self.deep_check:
                try: proxy.anonymity=await self._check_anonymity(proxy)
                except Exception: pass
        elif status==ProxyStatus.AUTH_REQUIRED:
            self._stats["auth"]+=1; proxy.auth_required=True; proxy.times_tested+=1
        elif status==ProxyStatus.TIMEOUT:
            self._stats["timeout"]+=1; proxy.times_tested+=1; proxy.consecutive_success=0
        else:
            self._stats["invalid"]+=1; proxy.times_tested+=1; proxy.consecutive_success=0
        proxy.uptime_percent=(proxy.consecutive_success/max(proxy.times_tested,1))*100
        proxy.last_checked=datetime.now(timezone.utc); return proxy

    async def validate_batch(self,proxies:List[Proxy],callback:Optional[Callable[[int,int],Any]]=None)->List[Proxy]:
        if not proxies: return []
        results:List[Proxy]=[]; total=len(proxies); done=0; lock=asyncio.Lock()
        async def _worker(q:asyncio.Queue):
            nonlocal done
            while True:
                try: p=q.get_nowait()
                except asyncio.QueueEmpty: break
                try: results.append(await self.validate(p))
                except Exception: pass
                async with lock: done+=1
                if callback: callback(done,total)
        q:asyncio.Queue=asyncio.Queue()
        for p in proxies: q.put_nowait(p)
        await asyncio.gather(*[_worker(q) for _ in range(min(self.max_concurrent,total))],return_exceptions=True)
        return results


class ProxyManager:
    def __init__(self):
        self.proxies:List[Proxy]=[]; self._index:Dict[str,int]={}; self._valid_cache:Optional[List[Proxy]]=None

    def _invalidate(self): self._valid_cache=None

    def add(self,proxy:Proxy):
        key=proxy.unique_key
        if key in self._index:
            idx=self._index[key]
            if proxy.is_valid and not self.proxies[idx].is_valid: self.proxies[idx]=proxy; self._invalidate()
            return
        self._index[key]=len(self.proxies); self.proxies.append(proxy); self._invalidate()

    def add_all(self,proxies:List[Proxy]):
        for p in proxies: self.add(p)

    def add_fast(self,ip:str,port:int,proto:ProxyType,source:str=""):
        key=f"{proto.value}:{ip}:{port}"
        if key in self._index: return
        self._index[key]=len(self.proxies); self.proxies.append(Proxy(ip=ip,port=port,protocol=proto,source_url=source))

    async def dedup(self): pass

    @property
    def valid_proxies(self)->List[Proxy]:
        if self._valid_cache is None: self._valid_cache=[p for p in self.proxies if p.is_valid]
        return self._valid_cache

    @property
    def auth_proxies(self)->List[Proxy]: return [p for p in self.proxies if p.is_auth]

    @property
    def alive_proxies(self)->List[Proxy]: return [p for p in self.proxies if p.is_alive]

    @property
    def invalid_proxies(self)->List[Proxy]: return [p for p in self.proxies if not p.is_alive and p.status!=ProxyStatus.UNCHECKED]

    def by_protocol(self,pt:ProxyType)->List[Proxy]:
        if pt==ProxyType.ALL: return list(self.valid_proxies)
        return [p for p in self.valid_proxies if p.protocol==pt]

    def by_anonymity(self,min_level:AnonymityLevel)->List[Proxy]:
        levels=[AnonymityLevel.ELITE,AnonymityLevel.ANONYMOUS,AnonymityLevel.TRANSPARENT]
        ok=set(levels[:levels.index(min_level)+1])
        return [p for p in self.valid_proxies if p.anonymity in ok]

    def by_country(self,codes:List[str])->List[Proxy]:
        s={c.upper() for c in codes}; return [p for p in self.valid_proxies if (p.country_code or "").upper() in s or (p.country or "").upper() in s]

    def by_speed(self,max_ms:int)->List[Proxy]: return [p for p in self.valid_proxies if 0<p.response_time_ms<=max_ms]

    def sort_speed(self)->List[Proxy]: return sorted(self.valid_proxies,key=lambda p:p.response_time_ms if p.response_time_ms>0 else 99999)

    def random_proxy(self,pt:Optional[ProxyType]=None)->Optional[Proxy]:
        pool=self.by_protocol(pt) if pt else self.valid_proxies; return random.choice(pool) if pool else None

    def get_statistics(self)->Dict[str,Any]:
        valid=self.valid_proxies; auth=self.auth_proxies
        cc:Dict[str,int]={}; pc:Dict[str,int]={}; ac:Dict[str,int]={}
        for p in valid:
            label=p.country or p.country_code or "Unknown"
            cc[label]=cc.get(label,0)+1
            pc[p.protocol.value]=pc.get(p.protocol.value,0)+1
            ac[p.anonymity.value]=ac.get(p.anonymity.value,0)+1
        speeds=[p.response_time_ms for p in valid if p.response_time_ms>0]
        avg=int(sum(speeds)/len(speeds)) if speeds else 0
        return {"total":len(self.proxies),"valid":len(valid),"auth":len(auth),"invalid":len(self.invalid_proxies),
                "unchecked":sum(1 for p in self.proxies if p.status==ProxyStatus.UNCHECKED),
                "countries":cc,"protocols":pc,"anonymity":ac,"avg_speed_ms":avg,
                "elite_count":ac.get("elite",0),"top_countries":sorted(cc.items(),key=lambda x:-x[1])[:10]}

    async def load_file(self,path:str,default_proto:ProxyType=ProxyType.HTTP):
        p=Path(path)
        if not p.exists(): return
        if p.suffix==".json":
            try:
                data=json.loads(p.read_text(encoding="utf-8"))
                for item in data:
                    if isinstance(item,str):
                        parsed=ProxyParser.normalize(item,default_proto)
                        if parsed: self.add(Proxy(ip=parsed[0],port=parsed[1],protocol=parsed[2],source_url=str(p)))
                    elif isinstance(item,dict):
                        try: self.add(Proxy.from_dict(item))
                        except Exception: pass
            except Exception: pass
        else:
            for line in p.read_text(encoding="utf-8",errors="replace").splitlines():
                parsed=ProxyParser.normalize(line,default_proto)
                if parsed: self.add(Proxy(ip=parsed[0],port=parsed[1],protocol=parsed[2],source_url=str(p)))


class DatabaseManager:
    def __init__(self): self._db:Optional[aiosqlite.Connection]=None; self._path=""

    async def init_db(self,path:str):
        if not HAS_AIOSQLITE: return
        self._path=path; self._db=await aiosqlite.connect(path); self._db.row_factory=aiosqlite.Row
        await self._db.executescript("""
            CREATE TABLE IF NOT EXISTS proxies (
                ip TEXT NOT NULL, port INTEGER NOT NULL, protocol TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'unchecked', anonymity TEXT NOT NULL DEFAULT 'unknown',
                response_time_ms INTEGER DEFAULT 0, country TEXT DEFAULT '', country_code TEXT DEFAULT '', city TEXT DEFAULT '', isp TEXT DEFAULT '',
                last_checked TEXT DEFAULT '', uptime_percent REAL DEFAULT 0.0,
                times_tested INTEGER DEFAULT 0, consecutive_success INTEGER DEFAULT 0,
                auth_required INTEGER DEFAULT 0, auth_username TEXT DEFAULT '', auth_password TEXT DEFAULT '',
                source_url TEXT DEFAULT '', metadata TEXT DEFAULT '{}',
                PRIMARY KEY (ip, port, protocol));
            CREATE INDEX IF NOT EXISTS idx_status ON proxies(status);
            CREATE INDEX IF NOT EXISTS idx_protocol ON proxies(protocol);
            CREATE INDEX IF NOT EXISTS idx_country ON proxies(country_code);""")
        try: await self._db.execute("ALTER TABLE proxies ADD COLUMN country_code TEXT DEFAULT ''")
        except Exception: pass
        cols=await self._db.execute("PRAGMA table_info(proxies)")
        col_names=[r[1] for r in await cols.fetchall()]
        if "country_code" not in col_names:
            try: await self._db.execute("ALTER TABLE proxies ADD COLUMN country_code TEXT DEFAULT ''"); await self._db.commit()
            except Exception: pass
        await self._db.commit()

    async def close(self):
        if self._db: await self._db.close(); self._db=None

    async def insert_batch(self,proxies:List[Proxy]):
        if not self._db: return
        rows=[(p.ip,p.port,p.protocol.value,p.status.value,p.anonymity.value,p.response_time_ms,p.country,p.country_code,p.city,p.isp,
               p.last_checked.isoformat(),p.uptime_percent,p.times_tested,p.consecutive_success,1 if p.auth_required else 0,
               p.auth_username or "",p.auth_password or "",p.source_url,json.dumps(p.metadata)) for p in proxies]
        try:
            await self._db.execute("BEGIN")
            await self._db.executemany(
                "INSERT OR REPLACE INTO proxies (ip,port,protocol,status,anonymity,response_time_ms,country,country_code,city,isp,last_checked,uptime_percent,times_tested,consecutive_success,auth_required,auth_username,auth_password,source_url,metadata) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",rows)
            await self._db.commit()
        except Exception:
            try: await self._db.rollback()
            except Exception: pass

    async def get_all_proxies(self)->List[Proxy]:
        if not self._db: return []
        try:
            cursor=await self._db.execute("SELECT * FROM proxies"); rows=await cursor.fetchall()
            return [Proxy.from_dict(dict(r)) for r in rows]
        except Exception: return []


class Exporter:
    @staticmethod
    def _ensure(p:str): Path(p).parent.mkdir(parents=True,exist_ok=True)

    def _write_list(self,proxies:List[Proxy],path:str,fmt:str="ip:port"):
        self._ensure(path)
        with open(path,"w",encoding="utf-8") as f:
            for p in proxies:
                if fmt=="ip:port": f.write(f"{p.ip}:{p.port}\n")
                elif fmt=="url": f.write(f"{p.url}\n")
                elif fmt=="proto": f.write(f"{p.protocol.value}://{p.ip}:{p.port}\n")

    async def export_smart(self,manager:ProxyManager,out_dir:str):
        root=Path(out_dir); valid=manager.valid_proxies
        for old in root.glob("*"):
            if old.is_file(): old.unlink()
        for old in root.glob("*/"):
            if old.is_dir():
                for f in old.iterdir(): f.unlink()
                old.rmdir()
        by_country:Dict[str,List[Proxy]]={}
        for p in valid:
            c=p.country_code.upper() if p.country_code else "UNKNOWN"
            by_country.setdefault(c,[]).append(p)
        http_list=manager.by_protocol(ProxyType.HTTP)
        socks5_list=manager.by_protocol(ProxyType.SOCKS5)
        fastest=sorted(valid,key=lambda p:p.response_time_ms if p.response_time_ms>0 else 99999)[:200]

        self._write_list(http_list,str(root/"http.txt"))
        self._write_list(socks5_list,str(root/"socks5.txt"))
        self._write_list(fastest,str(root/"fastest.txt"))

        country_dir=root/"by_country"; country_dir.mkdir(parents=True,exist_ok=True)
        for cc,country_list in sorted(by_country.items(),key=lambda x:-len(x[1])):
            self._write_list(sorted(country_list,key=lambda p:p.response_time_ms if p.response_time_ms>0 else 99999),str(country_dir/f"{cc}.txt"))

        return {"countries":len(by_country),"http":len(http_list),"socks5":len(socks5_list),"fastest":len(fastest),"valid":len(valid)}

    def _count_files(self,root:Path)->int:
        count=0
        for _ in root.rglob("*.txt"): count+=1
        for _ in root.rglob("*.json"): count+=1
        for _ in root.rglob("*.csv"): count+=1
        for _ in root.rglob("*.conf"): count+=1
        return count


if HAS_AIOHTTP_WEB:
    class WebServer:
        def __init__(self,manager:ProxyManager): self.manager=manager; self._runner=None
        async def _stats(self,request): return _aiohttp_web.json_response(self.manager.get_statistics())
        async def _proxies(self,request):
            proxies=self.manager.valid_proxies; proto=request.query.get("protocol")
            if proto and proto!="all":
                try: proxies=self.manager.by_protocol(ProxyType(proto))
                except ValueError: pass
            fmt=request.query.get("format","txt")
            if fmt=="json": return _aiohttp_web.json_response([p.to_dict() for p in proxies])
            return _aiohttp_web.Response(text="\n".join(f"{p.protocol.value}://{p.ip}:{p.port}" for p in proxies),content_type="text/plain")
        async def _random(self,request):
            p=self.manager.random_proxy()
            if p: return _aiohttp_web.json_response(p.to_dict())
            return _aiohttp_web.json_response({"error":"no proxies"},status=404)
        async def _health(self,request): return _aiohttp_web.json_response({"status":"ok","timestamp":datetime.now(timezone.utc).isoformat()})
        async def start(self,port:int=8080):
            app=_aiohttp_web.Application()
            app.router.add_get("/api/stats",self._stats); app.router.add_get("/api/proxies",self._proxies)
            app.router.add_get("/api/random",self._random); app.router.add_get("/api/health",self._health)
            self._runner=_aiohttp_web.AppRunner(app); await self._runner.setup()
            await _aiohttp_web.TCPSite(self._runner,"0.0.0.0",port).start()
        async def stop(self):
            if self._runner: await self._runner.cleanup()
else:
    class WebServer:
        def __init__(self,manager): self.manager=manager
        async def start(self,port=8080): raise RuntimeError("aiohttp.web not available. Install: pip install aiohttp")
        async def stop(self): pass


class Scheduler:
    def __init__(self): self._tasks:List[asyncio.Task]=[]; self._running=False
    async def start(self,interval_minutes:int,func:Callable):
        self._running=True
        async def _loop():
            while self._running:
                try: await func()
                except Exception: pass
                await asyncio.sleep(interval_minutes*60)
        self._tasks.append(asyncio.create_task(_loop()))
    async def stop(self):
        self._running=False
        for t in self._tasks: t.cancel()
        await asyncio.gather(*self._tasks,return_exceptions=True); self._tasks.clear()


class ConsoleUI:
    def __init__(self,use_color:bool=True,verbose:bool=False):
        self.use_color=use_color and HAS_RICH; self.verbose=verbose
        if self.use_color:
            try: self.console=Console()
            except Exception: self.console=None; self.use_color=False
        else: self.console=None
        self._progress=None; self._task_id=0

    def _print(self,msg="",style=""):
        try:
            if self.console: self.console.print(msg,style=style)
            else: print(msg)
        except Exception: print(msg)

    def print_banner(self):
        lines=["  ___  ___ _       _ _____ _     _____ "," |  \\/  |(_)     (_)_   _| |   |  _  |",
            " | .  . | _  _ __  _ | | | | | | | | |"," | |\\/| || || '_ \\| || | | | | | | | |",
            " | |  | || || | | || | | |_| | \\_/\\_/ "," \\_|  |_/|_||_| |_||_/  \\___/ \\___/  ","",
            "  Ultimate Proxy Parser & Validator  v3.1",f"Author: mrak66 | Telegram channel: @allwersia"]
        if self.use_color and HAS_RICH:
            try:
                banner=Text()
                for i,line in enumerate(lines):
                    sty="bold cyan" if i<6 else ("bold yellow" if i>=7 else "")
                    banner.append(line+"\n",style=sty)
                self._print(Panel(banner,border_style="cyan",subtitle="[dim]v3.1[/dim]")); return
            except Exception: pass
        print("="*52)
        for line in lines: print(line)
        print("="*52)

    def print_collecting(self,n:int):
        if self.use_color: self._print(f"  Collecting from [bold cyan]{n}[/bold cyan] sources...",style="bold blue")
        else: print(f"  Collecting from {n} sources...")

    def print_collected(self,n:int,total:int):
        if self.use_color: self._print(f"  Collected [bold green]{n}[/bold green] new (total: {total})",style="bold green")
        else: print(f"  Collected {n} new (total: {total})")

    def print_checking(self,n:int,conc:int):
        if self.use_color: self._print(f"  Checking [bold yellow]{n}[/bold yellow] proxies ([cyan]{conc}[/cyan] concurrent)...",style="bold yellow")
        else: print(f"  Checking {n} proxies ({conc} concurrent)...")

    def start_progress(self,total:int,desc:str="Checking"):
        if not self.console or not Progress: return
        try:
            cols=[SpinnerColumn(spinner_name="dots"),TextColumn("[progress.description]{task.description}"),BarColumn(bar_width=40),TextColumn("[progress.percentage]{task.percentage:>3.0f}%")]
            if ETAColumn is not None: cols.insert(len(cols)-1,ETAColumn())
            cols.append(TimeElapsedColumn())
            self._progress=Progress(*cols,console=self.console); self._progress.start()
            self._task_id=self._progress.add_task(desc,total=total)
        except Exception: self._progress=None

    def update_progress(self,done:int,total:int):
        if self._progress:
            try: self._progress.update(self._task_id,completed=done)
            except Exception: pass

    def stop_progress(self):
        if self._progress:
            try: self._progress.stop()
            except Exception: pass
            self._progress=None

    def print_stats(self,stats:Dict[str,Any]):
        if not self.console or not Table:
            for k,v in stats.items():
                if not isinstance(v,(dict,list)): print(f"  {k}: {v}")
            return
        try:
            t=Table(title="Results",box=box.ROUNDED,show_header=False)
            t.add_column("Metric",style="bold cyan"); t.add_column("Value",style="bold")
            t.add_row("Total",str(stats.get("total",0)))
            t.add_row("Valid (no auth)",f"[green]{stats.get('valid',0)}[/green]")
            t.add_row("Auth Required",f"[yellow]{stats.get('auth',0)}[/yellow]")
            t.add_row("Invalid",f"[red]{stats.get('invalid',0)}[/red]")
            t.add_row("Unchecked",f"[dim]{stats.get('unchecked',0)}[/dim]")
            t.add_row("Elite",f"[magenta]{stats.get('elite_count',0)}[/magenta]")
            t.add_row("Avg Speed",f"{stats.get('avg_speed_ms',0)}ms")
            self._print(t)
            if stats.get("top_countries"):
                t2=Table(title="Top Countries",box=box.SIMPLE); t2.add_column("Country",style="cyan"); t2.add_column("Count",justify="right",style="bold")
                for c,n in stats["top_countries"][:10]: t2.add_row(c,str(n))
                self._print(t2)
            if stats.get("protocols"):
                t3=Table(title="By Protocol",box=box.SIMPLE); t3.add_column("Protocol",style="cyan"); t3.add_column("Count",justify="right",style="bold")
                for p,n in stats["protocols"].items(): t3.add_row(p,str(n))
                self._print(t3)
        except Exception:
            for k,v in stats.items():
                if not isinstance(v,(dict,list)): print(f"  {k}: {v}")

    def print_proxy_table(self,proxies:List[Proxy],limit:int=20):
        if not self.console or not Table or not proxies: return
        try:
            t=Table(title=f"Top {min(limit,len(proxies))} Fastest",box=box.ROUNDED)
            t.add_column("#",style="dim",width=4); t.add_column("IP:Port",style="bold"); t.add_column("Proto",style="cyan")
            t.add_column("Anon",style="magenta"); t.add_column("Speed",justify="right"); t.add_column("Country",style="green"); t.add_column("Uptime",justify="right")
            anon_s={AnonymityLevel.ELITE:"bold magenta",AnonymityLevel.ANONYMOUS:"blue",AnonymityLevel.TRANSPARENT:"red",AnonymityLevel.UNKNOWN:"dim"}
            for i,p in enumerate(proxies[:limit]):
                s=anon_s.get(p.anonymity,"dim")
                t.add_row(str(i+1),f"{p.ip}:{p.port}",p.protocol.value,Text(p.anonymity.value,style=s) if Text else p.anonymity.value,f"{p.response_time_ms}ms",p.country or p.country_code or "-",f"{p.uptime_percent:.0f}%")
            self._print(t)
        except Exception:
            for i,p in enumerate(proxies[:limit]): print(f"  {i+1}. {p.ip}:{p.port}  {p.protocol.value}  {p.anonymity.value}  {p.response_time_ms}ms")

    def print_error(self,msg:str):
        try:
            if self.use_color and self.console: self.console.print(f"  [ERROR] {msg}",style="bold red")
            else: print(f"  [ERROR] {msg}",file=sys.stderr)
        except Exception: print(f"  [ERROR] {msg}",file=sys.stderr)

    def print_info(self,msg:str): self._print(f"  [INFO] {msg}",style="bold blue")
    def print_success(self,msg:str): self._print(f"  [OK] {msg}",style="bold green")
    def print_warning(self,msg:str): self._print(f"  [WARN] {msg}",style="bold yellow")

    def print_export_info(self,info:Dict[str,Any]):
        self.print_success(f"Exported to output/")
        self.print_info(f"HTTP: {info['http']} | SOCKS5: {info['socks5']} | Fastest: {info['fastest']} | Total valid: {info['valid']}")
        self.print_info(f"Countries: {info['countries']}")
        self.print_info(f"output/http.txt | output/socks5.txt | output/fastest.txt | output/by_country/")


async def run_collect(parser:ProxyParser,manager:ProxyManager,ui:ConsoleUI,args):
    n=count_total_sources() if args.sources<=0 else args.sources; ui.print_collecting(n)
    try: raw=await parser.collect_all(limit=args.sources if args.sources>0 else 0)
    except Exception as e: ui.print_error(f"Collect failed: {e}"); raw=[]
    before=len(manager.proxies)
    for ip,port,proto in raw: manager.add_fast(ip,port,proto,source="collected")
    manager._invalidate(); new_count=len(manager.proxies)-before
    ui.print_collected(new_count,len(manager.proxies)); return manager.proxies


async def run_check(manager:ProxyManager,checker:ProxyChecker,ui:ConsoleUI,args):
    to_check=[p for p in manager.proxies if p.status==ProxyStatus.UNCHECKED]
    if not to_check: ui.print_info("All proxies already checked"); return
    if args.protocol and args.protocol!="all":
        try:
            pt=ProxyType(args.protocol); keys={p.unique_key for p in to_check if p.protocol==pt}
            to_check=[p for p in to_check if p.unique_key in keys]
        except ValueError: pass
    if not to_check: ui.print_info("No proxies match filter"); return
    if args.max_check>0:
        random.shuffle(to_check); total_unc=len([p for p in manager.proxies if p.status==ProxyStatus.UNCHECKED])
        to_check=to_check[:args.max_check]; ui.print_info(f"Checking {len(to_check)} of {total_unc}")
    ui.print_checking(len(to_check),args.concurrent); ui.start_progress(len(to_check))
    try: results=await checker.validate_batch(to_check,callback=lambda d,t:ui.update_progress(d,t))
    except Exception as e: ui.print_error(f"Check failed: {e}"); results=to_check
    ui.stop_progress(); ui._print("")
    for r in results: manager.add(r)
    manager._invalidate()
    stats=checker.get_stats()
    ui.print_success(f"Checked {len(results)}: {stats['valid']} valid, {stats['auth']} auth, {stats['invalid']} dead, {stats['timeout']} timeout")


async def run_export(manager:ProxyManager,ui:ConsoleUI,args):
    out=Path(args.output_dir); out.mkdir(parents=True,exist_ok=True)
    exp=Exporter()
    try: info=await exp.export_smart(manager,str(out))
    except Exception as e: ui.print_error(f"Export failed: {e}"); return
    ui.print_export_info(info)


def parse_args()->argparse.Namespace:
    ap=argparse.ArgumentParser(description="Proxy Ultimate v3.1",formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"~{count_total_sources()} sources. Examples:\n  proxy.py --mode all --concurrent 500\n  proxy.py --mode all --deep --geoip\n  proxy.py --mode check --max-check 1000\n  proxy.py --mode serve --web-port 9090\n")
    ap.add_argument("--mode",choices=["collect","check","serve","all"],default="all")
    ap.add_argument("--sources",type=int,default=0)
    ap.add_argument("--concurrent",type=int,default=200)
    ap.add_argument("--timeout",type=float,default=10.0)
    ap.add_argument("--protocol",default="all",choices=["http","https","socks4","socks5","all"])
    ap.add_argument("--anonymity",default=None,choices=["transparent","anonymous","elite"])
    ap.add_argument("--max-speed",type=int,default=9999)
    ap.add_argument("--max-check",type=int,default=0)
    ap.add_argument("--deep",action="store_true")
    ap.add_argument("--geoip",action="store_true")
    ap.add_argument("--countries",default="")
    ap.add_argument("--output-dir",default="./output")
    ap.add_argument("--db-path",default="./proxies.db")
    ap.add_argument("--web-port",type=int,default=8080)
    ap.add_argument("--schedule",type=int,default=0)
    ap.add_argument("--no-color",action="store_true")
    ap.add_argument("--verbose",action="store_true")
    ap.add_argument("--log-level",default="WARNING",choices=["DEBUG","INFO","WARNING","ERROR"])
    ap.add_argument("--input-file",default=None)
    return ap.parse_args()


async def async_main():
    args=parse_args()
    logging.basicConfig(level=getattr(logging,args.log_level),format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",datefmt="%H:%M:%S")
    log=logging.getLogger("proxy_ultimate")
    ui=ConsoleUI(use_color=not args.no_color,verbose=args.verbose); ui.print_banner()
    manager=ProxyManager(); db=DatabaseManager()
    checker=ProxyChecker(timeout=args.timeout,max_concurrent=args.concurrent,deep_check=args.deep,geoip=args.geoip)
    parser=ProxyParser(timeout=args.timeout,max_concurrent=50); scheduler=Scheduler(); server=None
    shutdown=asyncio.Event()
    def _sig(s,f): shutdown.set()
    try: signal.signal(signal.SIGINT,_sig)
    except (OSError,ValueError): pass
    try: signal.signal(signal.SIGTERM,_sig)
    except (OSError,ValueError): pass
    if sys.platform=="win32":
        try: signal.signal(signal.SIGBREAK,_sig)
        except (OSError,ValueError): pass
    try:
        try:
            await db.init_db(args.db_path); existing=await db.get_all_proxies()
            if existing: manager.add_all(existing); log.info("Loaded %d from DB",len(existing))
        except Exception as e: log.warning("DB skip: %s",e)
        if args.input_file:
            try: await manager.load_file(args.input_file); log.info("Loaded from %s",args.input_file)
            except Exception as e: log.warning("File skip: %s",e)
        if args.mode in ("collect","all") and not shutdown.is_set(): await run_collect(parser,manager,ui,args)
        if args.mode in ("check","all") and not shutdown.is_set():
            await run_check(manager,checker,ui,args)
            try: await db.insert_batch(manager.proxies); log.info("Saved %d to DB",len(manager.proxies))
            except Exception: pass
        if args.geoip and not shutdown.is_set():
            need_geoip=[p for p in manager.proxies if p.needs_geoip]
            if need_geoip:
                unique_count=len(dict.fromkeys(p.ip for p in need_geoip))
                ui.print_info(f"GeoIP: {unique_count} unique IPs need lookup (batch: ip-api.com, fallback: ipwhois.app)")
                ui.start_progress(unique_count,desc="GeoIP batch")
                try:
                    enriched=await checker.geoip_enrich(manager.proxies,callback=lambda d,t:ui.update_progress(d,t) if isinstance(t,int) else None)
                    ui.stop_progress(); ui._print("")
                    ui.print_success(f"GeoIP: enriched {enriched} proxies ({unique_count} unique IPs)")
                    manager._invalidate()
                    try: await db.insert_batch(manager.proxies)
                    except Exception: pass
                except Exception as e:
                    ui.stop_progress(); ui._print("")
                    ui.print_error(f"GeoIP failed: {e}")
        if args.countries:
            try:
                codes=[c.strip() for c in args.countries.split(",")]
                ui.print_info(f"Country filter: {len(manager.by_country(codes))} from {args.countries}")
            except Exception: pass
        if args.max_speed<9999:
            try: ui.print_info(f"Speed filter: {len(manager.by_speed(args.max_speed))} < {args.max_speed}ms")
            except Exception: pass
        if args.anonymity:
            try:
                al=AnonymityLevel(args.anonymity); ui.print_info(f"Anonymity: {len(manager.by_anonymity(al))} {args.anonymity}")
            except Exception: pass
        try:
            stats=manager.get_statistics(); ui.print_stats(stats); ui.print_proxy_table(manager.sort_speed(),limit=20)
        except Exception as e: log.warning("Stats error: %s",e)
        if args.mode in ("check","all"):
            try: await run_export(manager,ui,args)
            except Exception as e: log.error("Export failed: %s",e)
        if args.mode in ("serve","all"):
            try:
                server=WebServer(manager); await server.start(args.web_port); ui.print_info(f"Web API: http://0.0.0.0:{args.web_port}")
                ui.print_info("  /api/stats  /api/proxies  /api/random  /api/health")
            except Exception as e: log.error("Server failed: %s",e)
        if args.schedule>0:
            ui.print_info(f"Auto-refresh every {args.schedule} min")
            async def _refresh():
                try: await run_collect(parser,manager,ui,args); await run_check(manager,checker,ui,args); await run_export(manager,ui,args); await db.insert_batch(manager.proxies)
                except Exception: pass
            try: await scheduler.start(args.schedule,_refresh)
            except Exception as e: log.error("Scheduler failed: %s",e)
        if args.mode in ("serve","all") and args.schedule<=0:
            ui.print_info("Press Ctrl+C to stop")
            try: await asyncio.wait_for(shutdown.wait(),timeout=None)
            except (KeyboardInterrupt,asyncio.CancelledError,asyncio.TimeoutError): pass
    except KeyboardInterrupt: log.info("KeyboardInterrupt")
    except Exception as e:
        log.exception("Fatal: %s",e); print(f"\nERROR: {type(e).__name__}: {e}",file=sys.stderr)
        import traceback; traceback.print_exc()
    finally:
        log.info("Cleaning up...")
        for fn in [scheduler.stop, lambda:parser.close(), lambda:checker.close(), lambda:db.close()]:
            try: await fn()
            except Exception: pass
        if server:
            try: await server.stop()
            except Exception: pass
        ui.print_success("Done")


def main():
    if sys.version_info<(3,10): print("Python 3.10+ required"); sys.exit(1)
    if not HAS_AIOHTTP: print("pip install aiohttp aiosqlite"); sys.exit(1)
    if not HAS_AIOSQLITE: print("[WARN] aiosqlite not installed — DB disabled")
    if not HAS_AIOHTTP_WEB: print("[WARN] aiohttp.web not available — server disabled")
    try: asyncio.run(async_main())
    except KeyboardInterrupt: print("\nInterrupted.")
    except Exception as e: print(f"\nFatal: {e}",file=sys.stderr); import traceback; traceback.print_exc(); sys.exit(1)


if __name__=="__main__":
    main()

https://raw.githubusercontent.com/zionaube512-sudo/live-vps-proxies/main/socks5.txt
