"""Admin UI for encrypted multi VPN-UI connections."""
from html import escape
import json
from flask import request, redirect, flash, abort
from .web import app, auth, check, page, token, db
from .config import load_config
from .multi_vpnui import list_panels, save_panel, set_panel_enabled, delete_panel, test_panel
from .vpnui import VPNUIClient

@app.get("/vpnui-panels")
@auth
def vpnui_panels_page():
    cfg=load_config()
    rows=list_panels(cfg.database_path)
    html='<p class="muted">هر پنل VPN-UI را با Inboundهای اختصاصی خودش ثبت کنید. رمزها با کلید رمزنگاری فعلی برنامه ذخیره می‌شوند. شناسه‌های عددی Inbound می‌توانند در سرورهای مختلف تکرار شوند؛ مسیر هرکدام با شناسه پنل مشخص می‌شود.</p>'
    html+='<section class="glass panel"><h3>افزودن پنل VPN-UI</h3><form method="post" action="/vpnui-panels/add" class="form-grid">'
    html+=f'<input type="hidden" name="_csrf" value="{token()}">'
    html+='<div><label>نام نمایشی</label><input class="field" name="name" maxlength="60" required></div>'
    html+='<div><label>نوع پنل</label><select class="field" name="panel_type"><option value="vpn_ui">VPN-UI</option><option value="sanaei">Sanaei</option><option value="3x_ui">3X-UI</option><option value="alireza_xui">Alireza X-UI</option></select></div>'
    html+='<div class="wide"><label>آدرس پایه HTTPS</label><input class="field" style="max-width:none;width:100%" name="base_url" placeholder="https://vpn.example.com:2053/base" required></div>'
    html+='<div><label>نام کاربری پنل (در صورت عدم استفاده از API Token)</label><input class="field" name="username"></div>'
    html+='<div><label>رمز عبور (در صورت عدم استفاده از API Token)</label><input class="field" type="password" name="password" autocomplete="new-password"></div>'
    html+='<div class="wide"><label>API Token (برای Sanaei و 3X-UI؛ ذخیره رمزگذاری‌شده)</label><input class="field" type="password" name="api_token" autocomplete="new-password"></div>'
    html+='<div class="wide"><label>شناسه Inboundها (با کاما جدا کنید)</label><input class="field" style="max-width:none;width:100%" name="inbound_ids" placeholder="1,2,7" required></div>'
    html+='<div><label><input type="checkbox" name="verify_tls" value="1" checked> بررسی گواهی TLS</label></div>'
    html+='<div><button class="btn">ثبت پنل</button></div></form></section>'
    html+='<section class="glass panel"><h3>پنل‌های ثبت‌شده</h3>'
    if not rows: html+='<div class="empty">هنوز پنل اضافه نشده است؛ تنظیمات فعلی نصب همچنان به‌عنوان پنل پیش‌فرض استفاده می‌شود.</div>'
    else:
        html+='<table><thead><tr><th>نام</th><th>نوع</th><th>آدرس</th><th>نام کاربری</th><th>Inboundها</th><th>وضعیت</th><th>عملیات</th></tr></thead><tbody>'
        for x in rows:
            try: ids=', '.join(map(str,json.loads(x["inbound_ids_json"] or '[]')))
            except Exception: ids='—'
            pid=int(x["id"]); active=bool(x["enabled"])
            html+=f'<tr><td>{escape(x["name"])}</td><td>{escape(x["panel_type"])}</td><td dir="ltr">{escape(x["base_url"])}</td><td>{escape(x["username"])}</td><td dir="ltr">{escape(ids)}</td><td><span class="pill">{"فعال" if active else "غیرفعال"}</span></td><td>'
            html+=f'<form method="post" action="/vpnui-panels/{pid}/toggle" style="display:inline"><input type="hidden" name="_csrf" value="{token()}"><input type="hidden" name="enabled" value="{0 if active else 1}"><button class="btn">{"غیرفعال‌کردن" if active else "فعال‌کردن"}</button></form> '
            html+=f'<form method="post" action="/vpnui-panels/{pid}/test" style="display:inline"><input type="hidden" name="_csrf" value="{token()}"><button class="btn">آزمایش اتصال</button></form></td></tr>'
        html+='</tbody></table>'
    html+='</section>'
    return page("مدیریت چند پنل VPN-UI",html)

@app.post("/vpnui-panels/add")
@auth
def vpnui_panels_add():
    check()
    cfg=load_config()
    from urllib.parse import urlparse
    from .security import SecretBox
    import json
    name=request.form.get("name","").strip()
    base=request.form.get("base_url","").strip().rstrip("/")
    username=request.form.get("username","").strip()
    password=request.form.get("password","")
    api_token=request.form.get("api_token","").strip()
    panel_type=request.form.get("panel_type","vpn_ui")
    verify=request.form.get("verify_tls")=="1"
    try:
        ids=[int(x.strip()) for x in request.form.get("inbound_ids","").split(",") if x.strip()]
        if not ids: raise ValueError("حداقل یک Inbound لازم است.")
        u=urlparse(base)
        if u.scheme!="https" or not u.hostname: raise ValueError("آدرس باید HTTPS معتبر باشد.")
        from .panels.factory import create_vpnui_client
        client=create_vpnui_client(panel_type,base,username,password,verify,False,api_token=api_token)
        async def probe():
            try: return await client.list_inbounds()
            finally: await client.close()
        live=__import__("asyncio").run(probe())
        live_ids={int(x.get("id")) for x in live if isinstance(x,dict) and x.get("id") is not None}
        missing=set(ids)-live_ids
        if missing: raise ValueError("این Inboundها در پنل مقصد پیدا نشدند: "+", ".join(map(str,sorted(missing))))
        save_panel(cfg.database_path,cfg.encryption_key,name=name,base_url=base,username=username,password=password,api_token=api_token,verify_tls=verify,inbound_ids=ids,panel_type=panel_type)
        flash("پنل ثبت شد و اتصال API و شناسه Inboundها با موفقیت بررسی شد.")
    except Exception as exc:
        flash("ثبت پنل انجام نشد: "+str(exc)[:350])
    return redirect("/vpnui-panels")

@app.post("/vpnui-panels/<int:panel_id>/toggle")
@auth
def vpnui_panels_toggle(panel_id):
    check()
    enabled=request.form.get("enabled")=="1"
    try:
        if not set_panel_enabled(load_config().database_path,panel_id,enabled): abort(404)
        flash("وضعیت پنل تغییر کرد. حساب‌های تاریخی حذف نشده‌اند.")
    except Exception as exc: flash("تغییر وضعیت ناموفق بود: "+str(exc)[:250])
    return redirect("/vpnui-panels")

@app.post("/vpnui-panels/<int:panel_id>/test")
@auth
def vpnui_panels_test(panel_id):
    check()
    try:
        rows=__import__("asyncio").run(test_panel(load_config(),panel_id))
        flash(f"اتصال موفق؛ {len(rows)} Inbound دریافت شد.")
    except Exception as exc: flash("آزمایش اتصال ناموفق بود: "+str(exc)[:300])
    return redirect("/vpnui-panels")
