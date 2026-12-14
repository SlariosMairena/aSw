"""
Gestión de WhatsApp Global de la Plataforma (editable desde SuperAdmin)
y WhatsApp Compartido (Plan Básico) vs. WhatsApp Propio (Plan Pro).
Usa `config_plataforma_saas` y `conexiones_whatsapp_comercio` sin alterar tablas existentes.
"""
import json
import re
import time
from typing import Any, Dict, Optional, Tuple
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.saas_models import ConexionWhatsappComercio, ConfigPlataformaSaaS
from app.services.whatsapp_provider import clean_whatsapp_phone

_GLOBAL_WA_CACHE: Tuple[float, Optional[Dict[str, str]]] = (0.0, None)


def get_global_whatsapp_config(db: Optional[Session] = None) -> Dict[str, str]:
    """Devuelve el número WhatsApp global y la instancia Evolution principal (BD con fallback a .env)."""
    global _GLOBAL_WA_CACHE
    now = time.monotonic()
    if _GLOBAL_WA_CACHE[1] is not None and (now - _GLOBAL_WA_CACHE[0]) < 30.0:
        return dict(_GLOBAL_WA_CACHE[1])

    num = (settings.WHATSAPP_BOT_PUBLIC_NUMBER or "").strip()
    inst = (settings.WHATSAPP_EVOLUTION_INSTANCE or "saas_bot_principal").strip()

    if db is not None:
        try:
            row = (
                db.query(ConfigPlataformaSaaS)
                .filter(ConfigPlataformaSaaS.clave == "whatsapp_global")
                .first()
            )
            if row and row.valor_json:
                parsed = json.loads(row.valor_json)
                if isinstance(parsed, dict):
                    if (parsed.get("numero_global") or "").strip():
                        num = str(parsed["numero_global"]).strip()
                    if (parsed.get("evolution_instance_global") or "").strip():
                        inst = str(parsed["evolution_instance_global"]).strip()
        except Exception:
            pass

    res = {"numero_global": num, "evolution_instance_global": inst}
    _GLOBAL_WA_CACHE = (now, res)
    return dict(res)


def save_global_whatsapp_config(
    db: Session,
    numero_global: str,
    evolution_instance_global: Optional[str] = None,
) -> Dict[str, str]:
    """Guarda el número WhatsApp global en Neon y refresca en memoria al instante."""
    global _GLOBAL_WA_CACHE
    num_clean = clean_whatsapp_phone(numero_global or "")
    inst_clean = re.sub(r"[^a-zA-Z0-9_-]", "", (evolution_instance_global or "").strip())[:60]
    current = get_global_whatsapp_config(db)
    final_num = num_clean or current["numero_global"]
    final_inst = inst_clean or current["evolution_instance_global"] or "saas_bot_principal"

    payload = {
        "numero_global": final_num,
        "evolution_instance_global": final_inst,
    }
    row = (
        db.query(ConfigPlataformaSaaS)
        .filter(ConfigPlataformaSaaS.clave == "whatsapp_global")
        .first()
    )
    if not row:
        row = ConfigPlataformaSaaS(
            clave="whatsapp_global",
            valor_json=json.dumps(payload, ensure_ascii=False),
        )
        db.add(row)
    else:
        row.valor_json = json.dumps(payload, ensure_ascii=False)
    db.commit()

    # Sincronizar en memoria y limpiar caché QR para que todos los enlaces se actualicen al instante
    settings.WHATSAPP_BOT_PUBLIC_NUMBER = final_num
    settings.WHATSAPP_EVOLUTION_INSTANCE = final_inst
    _GLOBAL_WA_CACHE = (time.monotonic(), dict(payload))
    try:
        from app.core.security import generate_qr_base64_data_uri
        generate_qr_base64_data_uri.cache_clear()
    except Exception:
        pass
    return payload


def _build_cfg_dict(
    row: Optional[ConexionWhatsappComercio],
    tenant_id: int,
    global_cfg: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    gcfg = global_cfg or get_global_whatsapp_config(None)
    default_num = (gcfg.get("numero_global") or settings.WHATSAPP_BOT_PUBLIC_NUMBER or "").strip()
    default_inst = (gcfg.get("evolution_instance_global") or settings.WHATSAPP_EVOLUTION_INSTANCE or "").strip()
    usa_propio = bool(row and row.activo and (row.numero_whatsapp or row.evolution_instance_name))
    num_propio = (row.numero_whatsapp or "").strip() if row else ""
    inst_propia = (row.evolution_instance_name or "").strip() if row else ""

    return {
        "tenant_id": int(tenant_id),
        "modo": "PROPIO" if usa_propio else "COMPARTIDO",
        "usa_numero_propio": usa_propio,
        "numero_propio": num_propio,
        "numero_plataforma": default_num,
        "numero_activo": num_propio if (usa_propio and num_propio) else default_num,
        "evolution_instance_name": inst_propia if (usa_propio and inst_propia) else default_inst,
        "instancia_propia": inst_propia,
        "modo_bot": (row.modo_bot or "SOLO_IA") if row else "SOLO_IA",
    }


def get_whatsapp_config_for_tenant(db: Session, tenant_id: int) -> Dict[str, Any]:
    gcfg = get_global_whatsapp_config(db)
    row = (
        db.query(ConexionWhatsappComercio)
        .filter(ConexionWhatsappComercio.tenant_id == int(tenant_id))
        .first()
    )
    return _build_cfg_dict(row, tenant_id, global_cfg=gcfg)


def get_whatsapp_config_map(db: Session) -> Dict[int, Dict[str, Any]]:
    gcfg = get_global_whatsapp_config(db)
    rows = db.query(ConexionWhatsappComercio).all()
    return {int(r.tenant_id): _build_cfg_dict(r, r.tenant_id, global_cfg=gcfg) for r in rows}


def save_whatsapp_config_superadmin(
    db: Session,
    tenant_id: int,
    usa_numero_propio: bool,
    numero_whatsapp: Optional[str] = "",
    evolution_instance_name: Optional[str] = "",
    modo_bot: str = "SOLO_IA",
) -> Dict[str, Any]:
    row = (
        db.query(ConexionWhatsappComercio)
        .filter(ConexionWhatsappComercio.tenant_id == int(tenant_id))
        .first()
    )
    num_clean = clean_whatsapp_phone(numero_whatsapp or "")
    num_formatted = f"+{num_clean}" if num_clean else ""
    inst_clean = re.sub(r"[^a-zA-Z0-9_-]", "", (evolution_instance_name or "").strip())[:60]

    if usa_numero_propio and not inst_clean:
        inst_clean = f"wa_comercio_{int(tenant_id)}"

    if not row:
        row = ConexionWhatsappComercio(
            tenant_id=int(tenant_id),
            provider="evolution_qr",
        )
        db.add(row)

    row.activo = bool(usa_numero_propio)
    if num_formatted or not usa_numero_propio:
        row.numero_whatsapp = num_formatted or row.numero_whatsapp
    if inst_clean:
        row.evolution_instance_name = inst_clean
    if modo_bot in ("SOLO_IA", "MENU_GUIADO", "HIBRIDO_IA"):
        row.modo_bot = modo_bot

    db.commit()
    db.refresh(row)
    return _build_cfg_dict(row, tenant_id, global_cfg=get_global_whatsapp_config(db))
