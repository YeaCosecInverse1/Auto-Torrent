"""Tracker list management and magnet URI enrichment for Slow/Stalled recovery."""
from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Iterable

from .core import atomic_write_text, extract_hash_from_magnet, normalize_info_hash

ALLOWED_TRACKER_SCHEMES = ("udp", "http", "https", "ws", "wss")

DEFAULT_TRACKERS: tuple[str, ...] = (
    "udp://93.158.213.92:1337/announce",
    "udp://151.242.104.187:80/announce",
    "udp://89.234.156.205:451/announce",
    "udp://185.121.168.96:1337/announce",
    "udp://43.250.54.126:6969/announce",
    "udp://109.201.134.183:80/announce",
    "udp://34.66.57.33:80/announce",
    "udp://34.66.57.33:1337/announce",
    "udp://211.75.210.221:80/announce",
    "udp://135.125.198.235:1984/announce",
    "http://211.75.205.187:6969/announce",
    "http://211.75.205.188:6969/announce",
    "udp://45.137.199.107:6969/announce",
    "udp://83.102.180.21:80/announce",
    "udp://23.157.120.14:6969/announce",
    "udp://209.141.59.25:6969/announce",
    "udp://65.109.28.17:6969/announce",
    "udp://95.217.80.20:6969/announce",
    "udp://95.217.80.22:6969/announce",
    "udp://65.109.28.33:6969/announce",
    "udp://tracker.opentrackr.org:1337/announce",
    "http://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://exodus.desync.com:6969/announce",
    "http://open.tracker.cl:1337/announce",
    "udp://tracker.qu.ax:6969/announce",
    "http://tracker.qu.ax:6969/announce",
    "udp://tracker-udp.gbitt.info:80/announce",
    "udp://tracker.bittor.pw:1337/announce",
    "udp://tracker.corpscorp.online:80/announce",
    "udp://tracker.dler.org:6969/announce",
    "http://tracker.dler.com:6969/announce",
    "udp://tracker2.dler.org:80/announce",
    "udp://tracker.ducks.party:1984/announce",
    "http://tracker2.dler.org:80/announce",
    "http://tracker.dler.org:6969/announce",
    "udp://explodie.org:6969/announce",
    "udp://tracker.nyaa.vc:6969/announce",
    "http://tracker.renfei.net:8080/announce",
    "udp://tracker.gmi.gd:6969/announce",
    "udp://tracker.t-rb.org:6969/announce",
    "udp://tracker.ixuexi.click:6969/announce",
    "udp://tracker.edkj.club:6969/announce",
    "https://t1.hloli.org:443/announce",
    "http://tracker.edkj.club:6969/announce",
    "udp://tracker.peerfect.org:6969/announce",
    "udp://tracker.opentrackr.com:6969/announce",
    "udp://tracker.ilibr.org:6969/announce",
    "udp://mail.segso.net:6969/announce",
    "udp://retracker01-msk-virt.corbina.net:80/announce",
    "https://track3r.site:443/announce",
    "udp://t.overflow.biz:6969/announce",
    "udp://bittorrent-tracker.e-n-c-r-y-p-t.net:1337/announce",
    "https://tracker.pmman.tech:443/announce",
    "https://ht.therarbg.to:443/announce",
    "http://t.overflow.biz:6969/announce",
    "udp://tracker.wildkat.net:6969/announce",
    "udp://tracker.004430.xyz:1337/announce",
    "udp://evan.im:6969/announce",
    "https://tracker.nekomi.cn:443/announce",
    "https://004430.xyz:443/announce",
    "http://004430.xyz:80/announce",
    "udp://tracker.skynetcloud.site:6969/announce",
    "udp://tr4ck3r.duckdns.org:6969/announce",
    "udp://ns575949.ip-51-222-82.net:6969/announce",
    "udp://martin-gebhardt.eu:25/announce",
    "http://tracker.mywaifu.best:6969/announce",
    "http://tracker.dhitechnical.com:6969/announce",
    "udp://tracker.filemail.com:6969/announce",
    "udp://seedpeer.net:6969/announce",
    "udp://open.ftorrent.com:443/announce",
    "udp://admin.52ywp.com:6969/announce",
    "https://tracker.7471.top:443/announce",
    "https://tr.nyacat.pw:443/announce",
    "https://open.ftorrent.com:443/announce",
    "http://tracker.waaa.moe:6969/announce",
    "http://tr.nyacat.pw:80/announce",
    "https://tracker.zhuqiy.com:443/announce",
    "udp://tracker.torrents.observer:80/announce",
    "udp://tracker.okade.pro:1337/announce",
    "udp://tracker.nyaa.net:6969/announce",
    "udp://tracker.evergarden.uk:1914/announce",
    "udp://tracker.cn.nyaa.net:6969/announce",
    "udp://tracker.23794.top:6969/announce",
    "udp://opentracker.lain.moscow:6969/announce",
    "udp://kolankoalastree.newtrackon.co.nz:1337/announce",
    "https://tracker.foreverpirates.co:443/announce",
    "http://tracker.zhuqiy.dgj055.icu:80/announce",
    "http://tracker.okade.pro:1337/announce",
    "http://tracker.23794.top:6969/announce",
    "http://tr.highstar.shop:80/announce",
    "http://opentracker.lain.moscow:6969/announce",
    "http://1337.abcvg.info:80/announce",
    "udp://whybother.torrentonline.cc:42069/announce",
    "udp://tracker.playground.ru:6969/announce",
    "udp://t2.itrus.su:1212/announce",
    "udp://t1.itrus.su:1212/announce",
    "udp://ipv4announce.sktorrent.eu:6969/announce",
    "udp://archive.torrentonline.cc:42069/announce",
    "https://t.213891.xyz:443/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://torrent.tracker.durukanbal.com:6969/announce",
    "http://wegkxfcivgx.ydns.eu:80/announce",
    "https://1.tracker.eu.org:443/announce",
    "udp://tracker.transfur.org:6969/announce",
    "udp://discover.curiousfacts.blog:6969/announce",
    "udp://stairs.lat:6969/announce",
    "https://tracker.vectahosting.eu:443/announce",
    "udp://tracker.bunk.im:6969/announce",
    "udp://su-data.com:6969/announce",
    "http://bt1.archive.org:6969/announce",
    "http://bt2.archive.org:6969/announce",
    "udp://announce.augrains.com:6969/announce",
    "https://tracker.augrains.com:443/announce",
    "udp://retracker.hotplug.ru:2710/announce",
    "udp://tracker.willy.pro:6969/announce",
    "https://tracker.yume-hatsuyuki.moe:443/announce",
    "http://tracker.ipv6tracker.ru:80/announce",
    "https://tracker.qingwapt.org:443/announce",
    "udp://tracker.dler.com:6969/announce",
    "http://tracker.beeimg.com:6969/announce",
    "udp://v2.iperson.xyz:6969/announce",
    "udp://tracker.alt.cx:6969/announce",
    "http://tracker.internetwarriors.net:1337/announce",
    "http://tracker.xn--djrq4gl4hvoi.top:80/announce",
    "http://ipv4announce.sktorrent.eu:6969/announce",
    "udp://opentracker2.lain.moscow:6969/announce",
    "udp://hidden.torrentonline.cc:42069/announce",
    "https://1337.abcvg.info:443/announce",
    "http://taciturn-shadow.spb.ru:6969/announce",
    "http://echostar.ddnsfree.com:8080/announce",
    "udp://tracker.bluefrog.pw:2710/announce",
    "udp://tracker.cyberia.is:6969/announce",
    "udp://ipv6.govt.hu:6969/announce",
    "udp://tracker.k.vu:6969/announce",
    "udp://anime-tracker.aruku.kro.kr:8081/announce",
    "udp://tracker.flatuslifir.is:6969/announce",
    "udp://tr3.ysagin.top:2715/announce",
    "udp://tracker.farted.net:6969/announce",
    "https://tracker.aburaya.live:443/announce",
    "udp://tracker.tryhackx.org:6969/announce",
    "udp://tracker.sela.st:6969/announce",
    "http://tracker4.itzmx.com:2710/announce",
    "udp://v6.vito-tracker.space:6969/announce",
    "http://tracker2.itzmx.com:6961/announce",
    "udp://tracker.fnix.net:6969/announce",
    "udp://tracker.theoks.net:6969/announce",
    "https://lattice.peerrelay.workers.dev:443/announce",
    "https://tracker.jdx3.org:443/announce",
    "http://tracker3.itzmx.com:6961/announce",
    "https://tracker.run.place:443/announce",
    "http://tracker.pcfreetime.com:6969/announce",
    "http://cn.pcfreetime.com:6969/announce",
    "http://tracker.bt4g.com:2095/announce",
    "http://tracker1.itzmx.com:8080/announce",
    "http://joczo.duckdns.org:6969/announce",
    "https://tracker.anibt.net:443/announce",
    "udp://p4p.arenabg.com:1337/announce",
    "http://open.acgtracker.com:1096/announce",
    "http://torrenttracker.nwc.acsalaska.net:6969/announce",
    "udp://6ahddutb1ucc3cp.ru:6969/announce",
    "udp://tracker1.myporn.club:9337/announce",
    "udp://tracker1.bt.moack.co.kr:80/announce",
    "http://bt.okmp3.ru:2710/announce",
    "http://tracker.skyts.net:6969/announce",
    "udp://tracker.breizh.pm:6969/announce",
    "udp://tracker.srv00.com:6969/announce",
    "udp://run.publictracker.xyz:6969/announce",
    "udp://www.2600.com:6969/announce",
    "udp://bt.ktrackers.com:6666/announce",
    "https://tracker.moeblog.cn:443/announce",
    "https://tracker.tamersunion.org:443/announce",
    "udp://tracker.wepzone.net:6969/announce",
    "udp://opentracker.io:6969/announce",
    "udp://tracker.iperson.xyz:6969/announce",
    "http://region.nl1.privex.cc:6969/announce",
    "udp://1c.premierzal.ru:6969/announce",
    "udp://d40969.acod.regrucolo.ru:6969/announce",
    "udp://tracker.0x7c0.com:6969/announce",
    "udp://ttk2.nbaonlineservice.com:6969/announce",
    "http://bvarf.tracker.sh:2086/announce",
    "udp://tracker.torrust-demo.com:6969/announce",
    "udp://retracker.lanta.me:2710/announce",
    "udp://shahidrazi.online:1984/announce",
    "udp://tracker.darkness.services:6969/announce",
    "udp://tracker.deadorbit.nl:6969/announce",
    "http://tracker.guguan.000.pe:80/announce",
    "https://threads.canofsocks.com:443/announce",
    "udp://bandito.byterunner.io:6969/announce",
    "https://tracker.bjut.jp:443/announce",
    "https://api.ipv4online.uk:443/announce",
    "https://tracker.leechshield.link:443/announce",
    "https://tr.zukizuki.org:443/announce",
    "https://tracker.moeking.me:443/announce",
    "udp://bt.rer.lol:6969/announce",
    "udp://tracker.valete.tf:9999/announce",
    "http://tracker.netmap.top:6969/announce",
    "https://tracker-zhuqiy.xn--1r3au8b.space:443/announce",
    "http://lucke.fenesisu.moe:6969/announce",
    "udp://torrent.i.ng:6969/announce",
    "http://tracker.lyretain.site:2710/announce",
    "http://ns3109441.mypdns.org:6969/announce",
    "https://tracker.expli.top:443/announce",
    "http://tracker.tritan.gg:8080/announce",
    "udp://tracker.plx.im:6969/announce",
    "udp://tracker.tvunderground.org.ru:3218/announce",
    "udp://v74853.hosted-by-vdsina.com:6969/announce",
    "https://tracker.guguan.us.kg:443/announce",
    "https://tracker.cutie.dating:443/announce",
    "https://ttracker.just-h.party:443/announce",
    "http://asiatorrent.ddns.net:51413/announce",
    "http://tracker.tricitytorrents.com:2710/announce",
    "http://asiatorrent.giize.com:51413/announce",
    "https://tracker.cangku.moe:443/announce",
    "udp://bt.bontal.net:6969/announce",
    "udp://vps-dd0a0715.vps.ovh.net:6969/announce",
    "udp://ibksturm.synology.me:6969/announce",
    "https://tracker.alaskantf.com:443/announce",
    "udp://tracker-de-2.cutie.dating:1337/announce",
    "udp://tracker.tnl.one:8000/announce",
    "udp://yuki.bt.bontal.net:6969/announce",
    "https://tracker.belmult.online:443/announce",
    "http://t.al.uy:80/announce",
    "http://tracker.chaoz.li:2710/announce",
    "https://cny.fan:443/announce",
    "udp://tracker.1h.is:1337/announce",
    "https://bittracker.nekosunevr.co.uk:443/announce",
    "https://tracker.iochimari.moe:443/announce",
    "http://play.aimisayo.com:6969/announce",
    "udp://tracker.x6c.co:6969/announce",
    "udp://laestrygonian.ooguy.com:9001/announce",
    "udp://tracker.opentorrent.top:6969/announce",
    "udp://lotus-eater.mywire.org:9001/announce",
    "udp://node01.torrentonline.cc:42069/announce",
    "http://trackr.appolon.dev:6969/announce",
    "https://tracker.bug38.com:443/announce",
    "http://tracker.file09.com:80/announce",
    "udp://tracker.orsvarn.com:6969/announce",
    "https://tracker.maya.no.eu.org:443/announce",
    "udp://anna.bt.bontal.net:6969/announce",
    "http://ipv6.rer.lol:6969/announce",
    "http://ipv4.rer.lol:2710/announce",
    "udp://tracker.sharebro.in:6969/announce",
    "https://tracker.manager.v6.navy:443/announce",
    "udp://navegador.click:6969/announce",
    "http://tracker.imgdump.lol:6969/announce",
    "https://tracker.puvvadi.net:443/announce",
    "https://tracker.novy.vip:443/announce",
    "udp://tracker.huadongblower.xyz:8080/announce",
    "udp://tracker.riverarmy.xyz:6969/announce",
    "udp://torrentvpn.club:6990/announce",
    "udp://uabits.today:6990/announce",
    "udp://node01.madtia.cc:42069/announce",
    "udp://node02.madtia.cc:42069/announce",
    "https://http1.torrust-tracker-demo.com:443/announce",
    "https://tracker.yggleak.top:443/announce",
    "udp://udp1.torrust-tracker-demo.com:6969/announce",
    "http://tracker.exe.in.th:6969/announce",
    "http://ftp.pet:2710/announce",
    "http://s1124554.ha012.t.mydomain.zone:80/announce",
    "https://wsad.run.place:443/announce",
    "http://s1130638.ha016.t.mydomain.zone:80/announce",
    "http://s1130639.ha009.t.mydomain.zone:80/announce",
    "http://s1130642.ha014.t.mydomain.zone:80/announce",
    "https://pybittrack.retiolus.net:443/announce",
    "http://bughome.de:2832/announce",
    "http://vps-c1adea63.vps.ovh.net:6969/announce",
    "http://66691337.xyz:6969/announce",
    "udp://coeus.torrentonline.cc:42069/announce",
    "http://bt.publicvm.com:8080/announce",
    "udp://yuptracker-eu.gaijinent.com:27022/announce",
    "udp://tracker.hismz.cn:6969/announce",
    "https://torrents.tmtime.dev:443/announce",
    "udp://tracker.ptrmc.net:6969/announce",
    "udp://trackthis.cyber.pz.it:1337/announce",
    "udp://wepzone.net:6969/announce",
    "udp://obey.torrentonline.cc:42069/announce",
    "udp://torrent.bowed.net:8081/announce",
    "http://siwserver.duckdns.org:9900/announce",
    "https://tracker.samcze.pl:443/announce",
    "udp://tracker.torrentclaw.com:1337/announce",
    "udp://cerf.cs.umd.edu:8000/announce",
    "udp://tr.btube3.com:2010/announce",
    "udp://tracker.aruku.ovh:8081/announce",
    "https://tracker.manager.itislove.cz:443/announce",
    "https://orgtgju.org:443/announce",
    "https://banananetwork.qzz.io:443/announce",
    "https://021912.xyz:443/announce",
    "udp://tracker.trackarr.org:6969/announce",
    "udp://tracker.dorcus.digital:1337/announce",
    "https://tracker.bigbewbs.online:443/announce",
    "http://de7c0e7a567e.sn.mynetname.net:59002/announce",
    "http://speedtest.iperson.xyz:6969/announce",
    "udp://torrentclub.online:1984/announce",
    "http://tracker.cbase.cc:6969/announce",
    "https://staticfile-bobcat.wasmer.app:443/announce",
    "udp://yuptracker.gaijinent.com:27022/announce",
    "udp://yuptracker-us.gaijinent.com:27022/announce",
    "udp://yuptracker-sa.gaijinent.com:27022/announce",
    "udp://tracker.nexusstream.eu:6969/announce",
    "udp://ds32244.seedhost.eu:6969/announce",
    "https://tracker.adgk.net:443/announce",
    "http://ydlkccp.dscloud.me:6969/announce",
    "https://edgev.duckdns.org:443/announce",
    "udp://tracker.cynma.tv:6969/announce",
    "udp://udp.tracker.linvk.com:6969/announce",
    "udp://tracker.govt.hu:6969/announce",
    "https://tracker.onetracker.net:443/announce",
    "udp://udp-tracker.adgk.net:6969/announce",
    "http://tracker.digital-alpha-world.de:6969/announce",
    "udp://kolanopentracker.airdns.org:3392/announce",
    "https://tracker.midnightprogrammer.net:443/announce",
    "udp://banzaitracker.com:2710/announce",
    "https://gargoyleperch.de:443/announce",
)


def _clean_tracker_url(raw: str) -> str:
    val = (raw or "").strip()
    if not val or val.startswith("#"):
        return ""
    parsed = urllib.parse.urlsplit(val)
    if parsed.scheme.lower() not in ALLOWED_TRACKER_SCHEMES or not parsed.netloc:
        return ""
    return val


def deduplicate_trackers(trackers: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in trackers:
        cleaned = _clean_tracker_url(raw)
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
    return out


def ensure_trackers_file(path: Path) -> Path:
    """Create database/trackers.txt seeded with DEFAULT_TRACKERS if it does not exist."""
    if not path.is_file():
        atomic_write_text(path, "\n".join(DEFAULT_TRACKERS) + "\n")
    return path


def load_trackers(path: Path | None = None, *, seed_if_missing: bool = True) -> list[str]:
    """Load deduplicated tracker URLs from path (auto-seeding defaults if missing)."""
    if path is None:
        return list(DEFAULT_TRACKERS)
    if not path.is_file():
        if seed_if_missing:
            ensure_trackers_file(path)
        else:
            return list(DEFAULT_TRACKERS)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return list(DEFAULT_TRACKERS)
    loaded = deduplicate_trackers(lines)
    return loaded if loaded else list(DEFAULT_TRACKERS)


def build_magnet_from_hash(info_hash: str, name: str = "", trackers: Iterable[str] = ()) -> str:
    ih = normalize_info_hash(info_hash)
    if not ih:
        raise ValueError(f"Invalid info_hash for magnet construction: {info_hash!r}")
    parts = [f"xt=urn:btih:{ih}"]
    if name:
        parts.append("dn=" + urllib.parse.quote(name, safe=""))
    for tr in deduplicate_trackers(trackers):
        parts.append("tr=" + urllib.parse.quote(tr, safe=""))
    return "magnet:?" + "&".join(parts)


def enrich_magnet(
    magnet: str,
    trackers: Iterable[str],
    *,
    display_name: str = "",
    max_trackers: int | None = None,
) -> str:
    """Preserve xt/dn/other params and existing trackers, then append deduplicated trackers."""
    raw = (magnet or "").strip()
    if not raw.lower().startswith("magnet:?"):
        ih = extract_hash_from_magnet(raw) or normalize_info_hash(raw)
        if not ih:
            raise ValueError("Cannot enrich invalid magnet URI without a valid btih hash")
        t_list = deduplicate_trackers(trackers)
        if max_trackers is not None:
            t_list = t_list[: max(0, int(max_trackers))]
        return build_magnet_from_hash(ih, display_name, t_list)

    query = raw[len("magnet:?") :]
    pairs = urllib.parse.parse_qsl(query, keep_blank_values=False)

    xt_vals: list[str] = []
    dn_vals: list[str] = []
    other_pairs: list[tuple[str, str]] = []
    existing_tr: list[str] = []

    for k, v in pairs:
        kl = k.lower()
        if kl == "xt":
            xt_vals.append(v)
        elif kl == "dn":
            dn_vals.append(v)
        elif kl == "tr":
            existing_tr.append(v)
        else:
            other_pairs.append((k, v))

    if not xt_vals:
        ih = extract_hash_from_magnet(raw)
        if ih:
            xt_vals.append(f"urn:btih:{ih}")
        else:
            raise ValueError("Magnet URI missing xt=urn:btih parameter")

    if not dn_vals and display_name:
        dn_vals.append(display_name)

    merged_tr = deduplicate_trackers([*existing_tr, *trackers])
    if max_trackers is not None:
        merged_tr = merged_tr[: max(0, int(max_trackers))]

    out_parts: list[str] = []
    for xt in xt_vals:
        out_parts.append("xt=" + urllib.parse.quote(xt, safe=":"))
    for dn in dn_vals:
        out_parts.append("dn=" + urllib.parse.quote(dn, safe=""))
    for k, v in other_pairs:
        out_parts.append(f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(v, safe='')}")
    for tr in merged_tr:
        out_parts.append("tr=" + urllib.parse.quote(tr, safe=""))
    return "magnet:?" + "&".join(out_parts)
