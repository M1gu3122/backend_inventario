"""Seed de demostracion idempotente (nunca se ejecuta en produccion).

Uso::

    DEMO_PASSWORD=... APP_ENV=demo python -m app.core.seed

La contrasena se lee exclusivamente de ``DEMO_PASSWORD``; no se escribe en
codigo ni se imprime. Los usuarios existentes no se modifican: solo se crean
los que faltan y se completan sus roles vigentes.
"""

from __future__ import annotations

import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config.database import get_engine
from app.config.security import hash_password, normalizar_correo
from app.config.settings import get_settings
from app.core.constants import DESCRIPCION_ROLES, ROLES
from app.models.catalogo import Area, Categoria, Empleado, Sede, Ubicacion
from app.repositories import audit_repo, usuario_repo

DEMO_USUARIOS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("admin@inventario.local", "Administrador Demo", ("admin",)),
    ("encargado@inventario.local", "Encargado Demo", ("encargado",)),
    ("tecnico@inventario.local", "Tecnico Demo", ("tecnico",)),
    ("auditor@inventario.local", "Auditor Demo", ("auditor",)),
    ("admin.encargado@inventario.local", "Admin y Encargado Demo", ("admin", "encargado")),
)

# Categorias predefinidas RN-060. Los nombres son de demostracion.
DEMO_CATEGORIAS: tuple[tuple[str, str], ...] = (
    ("COM", "Computadores"),
    ("MON", "Monitores"),
    ("IMP", "Impresoras"),
    ("SRV", "Servidores"),
    ("RED", "Redes"),
    ("PER", "Perifericos"),
    ("OTR", "Otros"),
)

DEMO_SEDE = ("DEMO", "Sede Demo", "Direccion Demo")
DEMO_AREA = ("DEMO", "Area Demo")
DEMO_UBICACION = ("DEMO", "Ubicacion Demo")
DEMO_EMPLEADO = ("DEMO-001", "Empleado Demo", "Cargo Demo")


def _por_codigo(sesion: Session, modelo, codigo: str):
    return sesion.scalars(
        select(modelo).where(func.upper(func.btrim(modelo.codigo)) == codigo)
    ).one_or_none()


def _auditar_catalogo(sesion: Session, *, entidad: str, obj, codigo: str) -> None:
    audit_repo.registrar(
        sesion,
        accion="catalogo_creado",
        entidad_tipo=entidad,
        entidad_id=obj.id,
        detalle={"origen": "seed", "codigo": codigo},
    )


def _asegurar_categorias(sesion: Session) -> tuple[int, int]:
    creadas = 0
    existentes = 0
    for codigo, nombre in DEMO_CATEGORIAS:
        categoria = _por_codigo(sesion, Categoria, codigo)
        if categoria is not None:
            existentes += 1
            continue
        categoria = Categoria(codigo=codigo, nombre=nombre, esquema_campos={})
        sesion.add(categoria)
        sesion.flush()
        _auditar_catalogo(sesion, entidad="categoria", obj=categoria, codigo=codigo)
        creadas += 1
    return creadas, existentes


def _asegurar_catalogo_demo(sesion: Session) -> dict[str, int]:
    """Crea una cadena sede/area/ubicacion/empleado DEMO sin sobrescribir nada."""

    creados = 0
    existentes = 0

    sede = _por_codigo(sesion, Sede, DEMO_SEDE[0])
    if sede is None:
        sede = Sede(codigo=DEMO_SEDE[0], nombre=DEMO_SEDE[1], direccion=DEMO_SEDE[2])
        sesion.add(sede)
        sesion.flush()
        _auditar_catalogo(sesion, entidad="sede", obj=sede, codigo=DEMO_SEDE[0])
        creados += 1
    else:
        existentes += 1

    if not sede.activa:
        # No se reactiva ni se sobrescribe un cambio existente del demo.
        return {"creados": creados, "existentes": existentes, "omitidos": 3}

    area = sesion.scalars(
        select(Area).where(
            Area.sede_id == sede.id,
            func.upper(func.btrim(Area.codigo)) == DEMO_AREA[0],
        )
    ).one_or_none()
    if area is None:
        area = Area(sede_id=sede.id, codigo=DEMO_AREA[0], nombre=DEMO_AREA[1])
        sesion.add(area)
        sesion.flush()
        _auditar_catalogo(sesion, entidad="area", obj=area, codigo=DEMO_AREA[0])
        creados += 1
    else:
        existentes += 1

    if not area.activa:
        return {"creados": creados, "existentes": existentes, "omitidos": 2}

    ubicacion = sesion.scalars(
        select(Ubicacion).where(
            Ubicacion.area_id == area.id,
            func.upper(func.btrim(Ubicacion.codigo)) == DEMO_UBICACION[0],
        )
    ).one_or_none()
    if ubicacion is None:
        ubicacion = Ubicacion(area_id=area.id, codigo=DEMO_UBICACION[0], nombre=DEMO_UBICACION[1])
        sesion.add(ubicacion)
        sesion.flush()
        _auditar_catalogo(sesion, entidad="ubicacion", obj=ubicacion, codigo=DEMO_UBICACION[0])
        creados += 1
    else:
        existentes += 1

    if not ubicacion.activa:
        return {"creados": creados, "existentes": existentes, "omitidos": 1}

    empleado = sesion.scalars(
        select(Empleado).where(func.upper(func.btrim(Empleado.documento)) == DEMO_EMPLEADO[0])
    ).one_or_none()
    if empleado is None:
        empleado = Empleado(
            documento=DEMO_EMPLEADO[0],
            nombre_completo=DEMO_EMPLEADO[1],
            ubicacion_id=ubicacion.id,
            cargo=DEMO_EMPLEADO[2],
        )
        sesion.add(empleado)
        sesion.flush()
        _auditar_catalogo(sesion, entidad="empleado", obj=empleado, codigo=DEMO_EMPLEADO[0])
        creados += 1
    else:
        existentes += 1

    return {"creados": creados, "existentes": existentes, "omitidos": 0}


def _asegurar_roles(sesion: Session) -> dict[str, object]:
    roles: dict[str, object] = {}
    for codigo in ROLES:
        rol = usuario_repo.obtener_rol_por_codigo(sesion, codigo)
        if rol is None:
            rol = usuario_repo.crear_rol(
                sesion,
                codigo=codigo,
                nombre=codigo.capitalize(),
                descripcion=DESCRIPCION_ROLES[codigo],
            )
        roles[codigo] = rol
    return roles


def ejecutar_seed(sesion: Session, password: str) -> dict[str, int]:
    roles = _asegurar_roles(sesion)
    creados = 0
    existentes = 0
    vinculos = 0
    for correo, nombre, codigos in DEMO_USUARIOS:
        correo = normalizar_correo(correo)
        usuario = usuario_repo.obtener_por_correo_para_actualizar(sesion, correo)
        if usuario is None:
            usuario = usuario_repo.crear_usuario(
                sesion,
                correo=correo,
                nombre_completo=nombre,
                hash_password=hash_password(password),
            )
            audit_repo.registrar(
                sesion,
                accion="usuario_creado",
                entidad_tipo="usuario",
                entidad_id=usuario.id,
                detalle={"origen": "seed", "correo": correo},
            )
            creados += 1
        else:
            existentes += 1
        for codigo in codigos:
            rol = roles[codigo]
            if usuario_repo.asignar_rol(sesion, usuario_id=usuario.id, rol_id=rol.id):
                vinculos += 1
    categorias_creadas, categorias_existentes = _asegurar_categorias(sesion)
    demo = _asegurar_catalogo_demo(sesion)
    sesion.commit()
    return {
        "usuarios_creados": creados,
        "usuarios_existentes": existentes,
        "roles_asignados": vinculos,
        "categorias_creadas": categorias_creadas,
        "categorias_existentes": categorias_existentes,
        "catalogo_creados": demo["creados"],
        "catalogo_existentes": demo["existentes"],
        "catalogo_omitidos": demo["omitidos"],
    }


def main() -> int:
    settings = get_settings()
    if settings.app_env == "production":
        print(
            "El seed de demostracion no se ejecuta con APP_ENV=production (entorno de produccion).",
            file=sys.stderr,
        )
        return 2
    password = settings.demo_password
    if not password or len(password) < 8:
        print(
            "DEMO_PASSWORD es obligatoria y debe tener al menos 8 caracteres.",
            file=sys.stderr,
        )
        return 2
    with Session(bind=get_engine()) as sesion:
        resultado = ejecutar_seed(sesion, password)
    print(
        "Seed demo completado: "
        f"{resultado['usuarios_creados']} creados, "
        f"{resultado['usuarios_existentes']} existentes, "
        f"{resultado['roles_asignados']} roles asignados."
    )
    print(
        "Catalogo demo: "
        f"{resultado['categorias_creadas']} categorias creadas / "
        f"{resultado['categorias_existentes']} existentes; "
        f"{resultado['catalogo_creados']} registros DEMO creados / "
        f"{resultado['catalogo_existentes']} existentes / "
        f"{resultado['catalogo_omitidos']} omitidos por padre inactivo."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
