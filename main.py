#!/usr/bin/env python3
import base64, hashlib, io, json, logging, os, random, secrets, socket, struct, threading, time, uuid

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(BASE, "server.json")
DEFAULT = {
    "server-ip": "", "server-port": 25565,
    "motd": "A Minecraft Server",
    "max-players": 20,
    "enable-status": True, "hide-online-players": False,
    "white-list": False, "enforce-secure-profile": True,
    "enable-query": False, "query.port": 25565,
    "level-name": "world",
    "version-name": "auto", "protocol": "auto",
    "fallback-version": "26.4.1",
    "players": [],
    "icon": "server-icon.png",
    "kick-message": "",
    "lan-broadcast": False,
    "log-to-file": False,
}
last_good = dict(DEFAULT)

def load_config():
    global last_good
    try:
        with open(CONFIG, encoding="utf-8-sig") as f:
            last_good = {**DEFAULT, **json.load(f)}
    except (OSError, ValueError, TypeError) as e:
        logging.warning("配置读取失败，沿用上一份：%s", e)
    return last_good

# 协议号 -> 版本名
VERSIONS = {
    47: "1.8.x", 107: "1.9", 108: "1.9.1", 109: "1.9.2", 110: "1.9.4", 210: "1.10.x",
    315: "1.11", 316: "1.11.2", 335: "1.12", 338: "1.12.1", 340: "1.12.2",
    393: "1.13", 401: "1.13.1", 404: "1.13.2", 477: "1.14", 480: "1.14.1", 485: "1.14.2",
    490: "1.14.3", 498: "1.14.4", 573: "1.15", 575: "1.15.1", 578: "1.15.2",
    735: "1.16", 736: "1.16.1", 751: "1.16.2", 753: "1.16.3", 754: "1.16.5",
    755: "1.17", 756: "1.17.1", 757: "1.18.1", 758: "1.18.2", 759: "1.19", 760: "1.19.2",
    761: "1.19.3", 762: "1.19.4", 763: "1.20.1", 764: "1.20.2", 765: "1.20.4",
    766: "1.20.6", 767: "1.21.1", 768: "1.21.3", 769: "1.21.4", 770: "1.21.5",
    771: "1.21.6", 772: "1.21.8", 773: "1.21.10", 774: "1.21.11",
    775: "26.1.x", 776: "26.2", 777: "26.3", 778: "26.4", 779: "26.4.1",
}

def version_name(c, protocol=None):
    if c["version-name"] != "auto":
        return c["version-name"]
    if c["protocol"] != "auto":
        protocol = int(c["protocol"])
    return VERSIONS.get(protocol, c["fallback-version"])

def component(value):
    return {"text": value} if isinstance(value, str) else value

def plain(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(map(plain, value))
    return value.get("text", "") + plain(value.get("extra", []))

def offline_uuid(name):
    return str(uuid.UUID(bytes=hashlib.md5(("OfflinePlayer:" + name).encode()).digest(), version=3))

# 现代协议 (1.7+)
def read_exact(s, n):
    data = b""
    while len(data) < n:
        chunk = s.recv(n - len(data))
        if not chunk:
            raise ConnectionError
        data += chunk
    return data

def read_varint(read):
    value = 0
    for i in range(5):
        b = read(1)[0]
        value |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            return value
    raise ValueError("VarInt 过长")

def varint(n):
    n &= 0xFFFFFFFF
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out

def string(text):
    raw = text.encode()
    return varint(len(raw)) + raw

def read_string(stream):
    return stream.read(read_varint(stream.read)).decode("utf-8", "replace")

def read_packet(s):
    length = read_varint(lambda n: read_exact(s, n))
    if not 0 < length <= 4096:
        raise ValueError("包长度异常")
    return io.BytesIO(read_exact(s, length))

def send_packet(s, packet_id, payload):
    body = varint(packet_id) + payload
    s.sendall(varint(len(body)) + body)

def status_json(c, protocol):
    info = {
        "version": {"name": version_name(c, protocol),
                    "protocol": protocol if c["protocol"] == "auto" else int(c["protocol"])},
        "players": {"max": c["max-players"], "online": len(c["players"])},
        "description": component(c["motd"]),
        "enforcesSecureChat": c["enforce-secure-profile"],
    }
    if c["players"] and not c["hide-online-players"]:
        names = random.sample(c["players"], min(12, len(c["players"])))
        info["players"]["sample"] = [{"name": n, "id": offline_uuid(n)} for n in names]
    icon = os.path.join(BASE, c["icon"]) if c["icon"] else ""
    if os.path.isfile(icon):
        with open(icon, "rb") as f:
            info["favicon"] = "data:image/png;base64," + base64.b64encode(f.read()).decode()
    return json.dumps(info, ensure_ascii=False)

def kick_reason(c, protocol, state, name):
    fixed = c["protocol"]
    if state == 3:
        return {"translate": "multiplayer.disconnect.transfers_disabled"}
    if fixed != "auto" and protocol != int(fixed):
        key = "outdated_client" if protocol < int(fixed) else "incompatible"
        return {"translate": "multiplayer.disconnect." + key, "with": [version_name(c)]}
    if c["kick-message"]:
        return component(c["kick-message"])
    if c["white-list"]:
        return {"translate": "multiplayer.disconnect.not_whitelisted"}
    if name in c["players"]:
        return {"translate": "multiplayer.disconnect.duplicate_login"}
    if len(c["players"]) >= c["max-players"]:
        return {"translate": "multiplayer.disconnect.server_full"}
    return {"translate": "multiplayer.disconnect.server_shutdown"}

# 旧版列表查询 (Beta 1.8 ~ 1.6)
def legacy(s, c):
    data = s.recv(1024)
    motd, online, maximum = plain(c["motd"]), len(c["players"]), c["max-players"]
    if data[1:2] == b"\x01":
        protocol = 127 if c["protocol"] == "auto" else c["protocol"]
        text = "\0".join(map(str, ["§1", protocol, version_name(c), motd, online, maximum]))
    else:
        clean = "".join(p if i == 0 else p[1:] for i, p in enumerate(motd.split("§")))
        text = f"{clean}§{online}§{maximum}"
    raw = text.encode("utf-16-be")
    s.sendall(b"\xff" + struct.pack(">H", len(raw) // 2) + raw)

def handle(s, ip):
    with s:
        s.settimeout(10)
        try:
            c = load_config()
            if s.recv(1, socket.MSG_PEEK) == b"\xfe":
                if c["enable-status"]:
                    legacy(s, c)
                return
            hs = read_packet(s)
            if read_varint(hs.read) != 0:
                return
            protocol = read_varint(hs.read)
            host = read_string(hs).split("\0")[0]
            hs.read(2)
            state = read_varint(hs.read)
            if state == 1:
                if not c["enable-status"]:
                    return
                logging.info("查询 ip=%s host=%r", ip, host)
                for _ in range(2):
                    packet = read_packet(s)
                    packet_id = read_varint(packet.read)
                    if packet_id == 0:
                        send_packet(s, 0, string(status_json(c, protocol)))
                    elif packet_id == 1:
                        send_packet(s, 1, packet.read(8))
                        break
            elif state in (2, 3):
                login = read_packet(s)
                read_varint(login.read)
                name = read_string(login)
                logging.info("尝试进服 ip=%s 玩家=%r", ip, name)
                reason = kick_reason(c, protocol, state, name)
                send_packet(s, 0, string(json.dumps(reason, ensure_ascii=False)))
                s.shutdown(socket.SHUT_WR)
                while s.recv(1024):
                    pass
        except (OSError, ValueError, IndexError):
            pass
        except Exception:
            logging.exception("处理出错，请检查配置")

# Query (GS4, UDP)
def cstr(*values):
    return b"".join(str(v).replace("\0", "").encode("utf-8", "replace") + b"\0" for v in values)

def query_reply(data, ip, key, c):
    if len(data) < 7 or data[:2] != b"\xfe\xfd":
        return None
    kind, session = data[2], data[3:7]
    token = int.from_bytes(hashlib.sha256(key + ip.encode()).digest()[:3], "big")
    if kind == 9:
        return b"\x09" + session + cstr(token)
    if kind != 0 or data[7:11] != struct.pack(">i", token):
        return None
    motd, online, port = plain(c["motd"]), len(c["players"]), c["server-port"]
    host = c["server-ip"] or "127.0.0.1"
    if len(data) < 15:
        return (b"\0" + session + cstr(motd, "SMP", c["level-name"], online, c["max-players"])
                + struct.pack("<H", port) + cstr(host))
    pairs = ["hostname", motd, "gametype", "SMP", "game_id", "MINECRAFT",
             "version", version_name(c), "plugins", "", "map", c["level-name"],
             "numplayers", online, "maxplayers", c["max-players"],
             "hostport", port, "hostip", host]
    return (b"\0" + session + b"splitnum\0\x80\0" + cstr(*pairs) + b"\0"
            + b"\x01player_\0\0" + cstr(*c["players"]) + b"\0")

def query_loop(sock):
    key = secrets.token_bytes(16)
    while True:
        try:
            data, addr = sock.recvfrom(1500)
            reply = query_reply(data, addr[0], key, load_config())
            if reply:
                sock.sendto(reply, addr)
        except OSError:
            time.sleep(0.1)
        except Exception:
            logging.exception("Query 出错")

def lan_loop():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while True:
        try:
            c = load_config()
            motd = plain(c["motd"]).replace("\n", " ")
            sock.sendto(f"[MOTD]{motd}[/MOTD][AD]{c['server-port']}[/AD]".encode(), ("224.0.2.60", 4445))
        except Exception as e:
            logging.warning("局域网广播失败：%s", e)
        time.sleep(1.5)

def main():
    logging.basicConfig(
        level=logging.INFO, format="[%(asctime)s] %(message)s")
    if not os.path.exists(CONFIG):
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(DEFAULT, f, ensure_ascii=False, indent=2)
        logging.info("已生成 server.json")
    c = load_config()
    if c["log-to-file"]:
        handler = logging.FileHandler(os.path.join(BASE, "access.log"), encoding="utf-8")
        handler.setFormatter(logging.Formatter("[%(asctime)s] %(message)s"))
        logging.getLogger().addHandler(handler)
    if c["enable-query"]:
        q = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        q.bind((c["server-ip"], c["query.port"]))
        threading.Thread(target=query_loop, args=(q,), daemon=True).start()
    if c["lan-broadcast"]:
        threading.Thread(target=lan_loop, daemon=True).start()
    slots = threading.BoundedSemaphore(100)

    def work(conn, ip):
        try:
            handle(conn, ip)
        finally:
            slots.release()

    with socket.create_server((c["server-ip"], c["server-port"])) as server:
        server.settimeout(1)
        logging.info("已启动，端口 %s", c["server-port"])
        try:
            while True:
                try:
                    conn, addr = server.accept()
                except socket.timeout:
                    continue
                if slots.acquire(blocking=False):
                    threading.Thread(target=work, args=(conn, addr[0]), daemon=True).start()
                else:
                    conn.close()
        except KeyboardInterrupt:
            logging.info("已停止")

if __name__ == "__main__":
    main()
