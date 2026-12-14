"""
Gestión de WhatsApp Compartido (Plan Básico — número por defecto del SaaS)
vs. WhatsApp Propio (Plan Pro — número e instancia Evolution dedicada del comercio).
Reutiliza la tabla `conexiones_whatsapp_comercio` sin alterar tablas existentes.
"""
import re
from typing import Any, Dict, Optional
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.saas_models import ConexionWhatsappComercio
from app.services.whatsapp_provider import clean_whatsapp_phone


def _build_cfg_dict(row: Optional[ConexionWhatsappComercio], tenant_id: int) -> Dict[str, Any]:
    default_num = (settings.WHATSAPP_BOT_PUBLIC_NUMBER or "").strip()
    default_inst = (settings.WHATSAPP_EVOLUTION_INSTANCE or "").strip()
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
    row = (
        db.query(ConexionWhatsappComercio)
        .filter(ConexionWhatsappComercio.tenant_id == int(tenant_id))
        .first()
    )
    return _build_cfg_dict(row, tenant_id)


def get_whatsapp_config_map(db: Session) -> Dict[int, Dict[str, Any]]:
    rows = db.query(ConexionWhatsappComercio).all()
    return {int(r.tenant_id): _build_cfg_dict(r, r.tenant_id) for r in rows}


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
    return _build_cfg_dict(row, tenant_id)
