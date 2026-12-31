"""Multi VPN-UI connection registry with encrypted credentials and explicit inbound routing."""
from __future__ import annotations
import asyncio, json, sqlite3
from .security import SecretBox

def ensure_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS vpnui_panels(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL UNIQUE COLLATE NOCASE,
      base_url TEXT NOT NULL,
      username TEXT NOT NULL,
      password_enc TEXT NOT NULL,
      verify_tls INTEGER NOT NULL DEFAULT 1,
      enabled INTEGER NOT NULL DEFAULT 1,
      inbound_ids_json TEXT NOT NULL DEFAULT '[]',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    columns={row[1] for row in conn.execute("PRAGMA table_info(vpnui_panels)")}
    if "panel_type" not in columns:
        conn.execute("ALTER TABLE vpnui_panels ADD COLUMN panel_type TEXT NOT NULL DEFAULT 'vpn_ui'")
    if "api_token_enc" not in columns:
        conn.execute("ALTER TABLE vpnui_panels ADD COLUMN api_token_enc TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vpnui_panels_enabled ON vpnui_panels(enabled,id)")

def list_panels(path):
    with sqlite3.connect(path) as c:
        c.row_factory=sqlite3.Row
        ensure_schema(c)
        rows=c.execute("SELECT id,name,panel_type,base_url,username,verify_tls,enabled,inbound_ids_json,created_at FROM vpnui_panels ORDER BY id").fetchall()
        return [dict(r) for r in rows]

def save_panel(path,key,*,panel_id=None,name,base_url,username="",password="",api_token="",verify_tls=True,inbound_ids=(),panel_type="vpn_ui"):
    from urllib.parse import urlparse
    name=" ".join(str(name).split())[:60]
    base_url=str(base_url).strip().rstrip("/")
    username=str(username).strip()
    api_token=str(api_token or "").strip()
    if not name: raise ValueError("نام پنل الزامی است.")
    from .panels.registry import get_panel_spec
    spec=get_panel_spec(panel_type)
    if not spec.driver or spec.key not in ("vpn_ui","sanaei","3x_ui","alireza_xui"):
        raise ValueError("نوع پنل X-UI انتخاب‌شده در این نسخه درایور فعال ندارد.")
    if spec.key in {"sanaei", "3x_ui"}:
        if not api_token and not (username and password):
            raise ValueError(f"برای {spec.title} باید API Token یا نام کاربری و رمز عبور وارد شود.")
    elif api_token:
        raise ValueError("API Token فقط برای Sanaei و 3X-UI پشتیبانی می‌شود.")
    elif not (username and password):
        raise ValueError("نام کاربری و رمز عبور الزامی است.")
    u=urlparse(base_url)
    if u.scheme!="https" or not u.hostname or u.username or u.password: raise ValueError("آدرس پنل باید HTTPS معتبر و بدون اطلاعات ورود داخل URL باشد.")
    ids=sorted({int(x) for x in inbound_ids if str(x).strip()})
    if not ids or any(x<=0 for x in ids): raise ValueError("حداقل یک شناسه Inbound معتبر وارد کنید.")
    with sqlite3.connect(path) as c:
        c.row_factory=sqlite3.Row
        ensure_schema(c)
        enc=SecretBox(key).enc(password) if password else ""
        token_enc=SecretBox(key).enc(api_token) if api_token else ""
        if panel_id:
            cur=c.execute("""UPDATE vpnui_panels SET name=?,panel_type=?,base_url=?,username=?,password_enc=?,api_token_enc=?,verify_tls=?,inbound_ids_json=?,updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (name,spec.key,base_url,username,enc,token_enc,int(bool(verify_tls)),json.dumps(ids),int(panel_id)))
            if cur.rowcount!=1: raise ValueError("پنل پیدا نشد.")
            result=int(panel_id)
        else:
            cur=c.execute("""INSERT INTO vpnui_panels(name,panel_type,base_url,username,password_enc,api_token_enc,verify_tls,inbound_ids_json) VALUES(?,?,?,?,?,?,?,?)""",
                (name,spec.key,base_url,username,enc,token_enc,int(bool(verify_tls)),json.dumps(ids)))
            result=int(cur.lastrowid)
        c.commit()
        return result

def set_panel_enabled(path,panel_id,enabled):
    with sqlite3.connect(path) as c:
        ensure_schema(c)
        cur=c.execute("UPDATE vpnui_panels SET enabled=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(int(bool(enabled)),int(panel_id)))
        c.commit()
        return cur.rowcount==1

def delete_panel(path,panel_id):
    with sqlite3.connect(path) as c:
        ensure_schema(c)
        # Historical accounts/orders retain panel_id; deletion would make their origin unresolvable.
        cur=c.execute("UPDATE vpnui_panels SET enabled=0,updated_at=CURRENT_TIMESTAMP WHERE id=?",(int(panel_id),))
        c.commit()
        return cur.rowcount==1

def panel_client(cfg,panel_id=None,inbound_id=None):
    if panel_id is not None:
        try:
            selected=int(panel_id)
        except (TypeError,ValueError) as exc:
            raise ValueError("شناسه پنل VPN-UI معتبر نیست.") from exc
        if selected<0:
            raise ValueError("شناسه پنل VPN-UI نمی‌تواند منفی باشد.")
        if selected==0:
            from .panels.factory import create_vpnui_client
            return create_vpnui_client(getattr(cfg,"panel_type","vpn_ui"),cfg.panel_base_url,cfg.panel_username,cfg.panel_password,cfg.verify_tls,cfg.dry_run,api_token=getattr(cfg,"panel_api_token",None))
    if panel_id is not None or inbound_id is not None:
        conn=sqlite3.connect(cfg.database_path,timeout=5); conn.row_factory=sqlite3.Row
        try:
            ensure_schema(conn)
            if panel_id is not None:
                row=conn.execute("SELECT * FROM vpnui_panels WHERE id=?",(selected,)).fetchone()
                if row is None:
                    raise ValueError("پنل VPN-UI انتخاب‌شده پیدا نشد؛ از اتصال پیش‌فرض استفاده نمی‌شود.")
            else:
                try:
                    wanted=int(inbound_id)
                except (TypeError,ValueError) as exc:
                    raise ValueError("شناسه Inbound معتبر نیست.") from exc
                matches=[]
                for candidate in conn.execute("SELECT * FROM vpnui_panels"):
                    try:
                        ids={int(value) for value in json.loads(candidate["inbound_ids_json"] or "[]")}
                    except (TypeError,ValueError):
                        raise ValueError("نگاشت Inbound یکی از پنل‌ها خراب است.")
                    if wanted in ids: matches.append(candidate)
                if len(matches)>1: raise ValueError("Inbound به بیش از یک پنل متصل است؛ شناسه پنل را مشخص کنید.")
                row=matches[0] if matches else None
            if row:
                if not row["enabled"]: raise ValueError("پنل مبدأ این سرویس غیرفعال است؛ ابتدا آن را فعال کنید.")
                from .panels.factory import create_vpnui_client
                api_token = SecretBox(cfg.encryption_key).dec(row["api_token_enc"]) if row["api_token_enc"] else ""
                password = SecretBox(cfg.encryption_key).dec(row["password_enc"]) if row["password_enc"] else ""
                return create_vpnui_client(row["panel_type"],row["base_url"],row["username"],password,bool(row["verify_tls"]),cfg.dry_run,api_token=api_token)
        finally: conn.close()
    from .panels.factory import create_vpnui_client
    return create_vpnui_client(getattr(cfg,"panel_type","vpn_ui"),cfg.panel_base_url,cfg.panel_username,cfg.panel_password,cfg.verify_tls,cfg.dry_run,api_token=getattr(cfg,"panel_api_token",None))

def panel_client_for_account(cfg, account):
    """Open the exact stored or safely inferred VPN-UI connection for an account.

    Legacy NULL routes are resolved once and persisted as a positive registry ID
    or 0 for the explicit legacy default, so later registry changes cannot reroute
    the account.
    """
    panel_id = account["panel_id"]
    if panel_id is None:
        from .panel_routing import resolve_vpnui_panel_id
        panel_id = resolve_vpnui_panel_id(
            cfg.database_path, int(account["inbound_id"]))
        account_id = account["id"]
        with sqlite3.connect(cfg.database_path, timeout=5) as conn:
            conn.execute(
                "UPDATE accounts SET panel_id=? WHERE id=? AND panel_id IS NULL",
                (int(panel_id), int(account_id)))
            conn.commit()
    return panel_client(cfg, panel_id=int(panel_id))


async def existing_usernames_for_route(cfg, inbound_id, panel_id=None, representative_id=None):
    """Check a username against the exact VPN-UI route that will provision the order."""
    if representative_id is not None:
        from .representative_panel import panel_for_representative
        client = panel_for_representative(cfg, int(representative_id))
    elif panel_id is not None:
        client = panel_client(cfg, panel_id=int(panel_id))
    else:
        client = panel_client(cfg, inbound_id=int(inbound_id))
    try:
        return await client.existing_usernames([int(inbound_id)])
    finally:
        await client.close()


async def test_panel(cfg,panel_id):
    client=panel_client(cfg,panel_id=panel_id)
    try:
        rows=await client.list_inbounds()
        return [{"id":int(x.get("id") or 0),"protocol":str(x.get("protocol") or ""),"port":int(x.get("port") or 0),"enabled":bool(x.get("enable"))} for x in rows if isinstance(x,dict)]
    finally: await client.close()


async def list_all_inbounds(cfg):
    """Read live Inbounds from the legacy panel and every enabled mapped VPN-UI panel.

    Registered panels expose only the Inbound IDs explicitly mapped to that panel.
    The route identity is (panel_id, inbound_id), so numeric IDs may repeat on different servers.
    """
    from .protocols import normalize_protocol
    rows = []
    clients = []
    # Native-only installations intentionally have no legacy X-UI endpoint.
    # Do not attempt a request against an empty URL.
    if cfg.panel_base_url and (getattr(cfg, "panel_api_token", None) or (cfg.panel_username and cfg.panel_password)):
        from .panels.factory import create_vpnui_client
        legacy = create_vpnui_client(getattr(cfg,"panel_type","vpn_ui"),cfg.panel_base_url,cfg.panel_username,cfg.panel_password,cfg.verify_tls,False,api_token=getattr(cfg,"panel_api_token",None))
        clients.append((legacy, None, None, "پیش‌فرض", getattr(cfg,"panel_type","vpn_ui")))
    for panel in list_panels(cfg.database_path):
        if not panel["enabled"]:
            continue
        client = panel_client(cfg, panel_id=int(panel["id"]))
        try:
            mapped_ids = {int(x) for x in json.loads(panel.get("inbound_ids_json") or "[]")}
        except (TypeError, ValueError):
            mapped_ids = set()
        clients.append((client, int(panel["id"]), mapped_ids, str(panel["name"]), str(panel["panel_type"])))
    try:
        seen = set()
        for client, panel_id, mapped_ids, panel_name, panel_type in clients:
            live = await client.list_inbounds()
            for item in live or []:
                if not isinstance(item, dict):
                    continue
                try:
                    inbound_id = int(item.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                if inbound_id <= 0:
                    continue
                if mapped_ids is not None and inbound_id not in mapped_ids:
                    continue
                route_key = (panel_id, inbound_id)
                if route_key in seen:
                    raise ValueError(f"Inbound ID {inbound_id} در اتصال «{panel_name}» تکراری است.")
                seen.add(route_key)
                row = dict(item)
                row["protocol"] = normalize_protocol(row.get("protocol"))
                row["_panel_id"] = panel_id
                row["_panel_name"] = panel_name
                row["_panel_type"] = panel_type
                rows.append(row)
        return rows
    finally:
        await asyncio.gather(*(client.close() for client, _, _, _, _ in clients), return_exceptions=True)
