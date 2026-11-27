"""Append-only real, privilegios de los roles y persistencia de rechazos."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.audit_log import AuditLog
from app.repositories import audit_repo
from tests.helpers import iniciar_sesion


async def test_login_fallido_persiste_pese_al_401(cliente, crear_usuario, consulta) -> None:
    crear_usuario("persistente@inventario.local", roles=("tecnico",))
    respuesta = await iniciar_sesion(cliente, "persistente@inventario.local", "mala")
    assert respuesta.status_code == 401
    assert consulta("SELECT count(*) AS total FROM audit_logs")[0].total == 1
    assert consulta("SELECT count(*) AS total FROM intentos_acceso")[0].total == 1


async def test_audit_logs_es_append_only_para_el_rol_app(
    cliente, crear_usuario, sesion_app
) -> None:
    crear_usuario("auditoria@inventario.local", roles=("tecnico",))
    await iniciar_sesion(cliente, "auditoria@inventario.local", "mala")

    with pytest.raises(DBAPIError):
        sesion_app.execute(AuditLog.__table__.update().values(accion="logout"))
        sesion_app.commit()
    sesion_app.rollback()

    with pytest.raises(DBAPIError):
        sesion_app.execute(AuditLog.__table__.delete())
        sesion_app.commit()
    sesion_app.rollback()


async def test_trigger_bloquea_update_y_delete_incluso_al_migrador(
    cliente, crear_usuario, motor_migrador
) -> None:
    crear_usuario("trigger@inventario.local", roles=("tecnico",))
    await iniciar_sesion(cliente, "trigger@inventario.local", "mala")

    with pytest.raises(DBAPIError), motor_migrador.begin() as conexion:
        conexion.execute(AuditLog.__table__.update().values(accion="logout"))

    with pytest.raises(DBAPIError), motor_migrador.begin() as conexion:
        conexion.execute(AuditLog.__table__.delete())


async def test_rol_app_sin_delete_truncate_ni_ddl(
    cliente, crear_usuario, sesion_app, consulta
) -> None:
    crear_usuario("privilegios@inventario.local", roles=("admin",))

    with pytest.raises(DBAPIError):
        sesion_app.execute(AuditLog.__table__.delete())
        sesion_app.commit()
    sesion_app.rollback()

    with pytest.raises(DBAPIError):
        sesion_app.execute(text("TRUNCATE TABLE audit_logs"))
    sesion_app.rollback()

    with pytest.raises(DBAPIError):
        sesion_app.execute(text("CREATE TABLE tabla_prohibida (id int)"))
    sesion_app.rollback()

    privilegios = consulta(
        "SELECT has_table_privilege('inventario_app', 'audit_logs', 'UPDATE') AS puede_update, "
        "has_table_privilege('inventario_app', 'audit_logs', 'DELETE') AS puede_delete, "
        "has_table_privilege('inventario_app', 'audit_logs', 'INSERT') AS puede_insert, "
        "has_table_privilege('inventario_app', 'usuarios', 'DELETE') AS borra_usuarios, "
        "has_schema_privilege('inventario_app', 'public', 'CREATE') AS crea_esquema"
    )[0]
    assert privilegios.puede_update is False
    assert privilegios.puede_delete is False
    assert privilegios.puede_insert is True
    assert privilegios.borra_usuarios is False
    assert privilegios.crea_esquema is False


def test_tablas_pertenecen_al_migrador(consulta) -> None:
    propietarios = consulta(
        "SELECT relname, pg_get_userbyid(relowner) AS propietario "
        "FROM pg_class WHERE relname IN "
        "('roles','usuarios','usuarios_roles','refresh_tokens','intentos_acceso','audit_logs')"
    )
    assert len(propietarios) == 6
    assert {fila.propietario for fila in propietarios} == {"inventario_migrador"}


def test_usuarios_roles_solo_admite_revocacion(crear_usuario, motor_migrador) -> None:
    usuario = crear_usuario("revocacion@inventario.local", roles=("admin",))
    with motor_migrador.begin() as conexion:
        assert conexion.execute(
            text(
                "UPDATE usuarios_roles SET revocado_en = now(), revocado_por = :actor "
                "WHERE usuario_id = :usuario_id RETURNING id"
            ),
            {"actor": usuario["id"], "usuario_id": usuario["id"]},
        ).first()

    with pytest.raises(DBAPIError), motor_migrador.begin() as conexion:
        conexion.execute(
            text(
                "UPDATE usuarios_roles SET revocado_en = NULL, revocado_por = NULL "
                "WHERE usuario_id = :usuario_id"
            ),
            {"usuario_id": usuario["id"]},
        )

    with pytest.raises(DBAPIError), motor_migrador.begin() as conexion:
        conexion.execute(
            text("DELETE FROM usuarios_roles WHERE usuario_id = :usuario_id"),
            {"usuario_id": usuario["id"]},
        )

    with pytest.raises(DBAPIError):
        with motor_migrador.begin() as conexion:
            conexion.execute(
                text(
                    "UPDATE usuarios_roles SET rol_id = "
                    "(SELECT id FROM roles WHERE codigo = 'auditor') "
                    "WHERE usuario_id = :usuario_id"
                ),
                {"usuario_id": usuario["id"]},
            )


def test_accion_de_auditoria_fuera_de_lista_es_rechazada(sesion_app) -> None:
    with pytest.raises(ValueError):
        audit_repo.registrar(sesion_app, accion="borrado_masivo")


async def test_detalle_de_auditoria_debe_ser_objeto(cliente, crear_usuario, sesion_app) -> None:
    crear_usuario("detalle@inventario.local", roles=("tecnico",))
    await iniciar_sesion(cliente, "detalle@inventario.local", "mala")
    with pytest.raises(DBAPIError):
        sesion_app.execute(
            text("INSERT INTO audit_logs (accion, detalle) VALUES ('login_fallido', '[]'::jsonb)")
        )
        sesion_app.commit()
    sesion_app.rollback()


async def test_auditoria_de_logout(cliente, crear_usuario, consulta) -> None:
    from tests.helpers import ORIGEN, sesion_valida

    crear_usuario("audit-logout@inventario.local", roles=("tecnico",))
    _, _, refresh = await sesion_valida(
        cliente, "audit-logout@inventario.local", "Contrasena-Prueba-2026"
    )
    respuesta = await cliente.post(
        "/api/v1/auth/logout",
        headers={"Origin": ORIGEN, "Cookie": f"refresh_token={refresh}"},
    )
    assert respuesta.status_code == 204
    acciones = consulta("SELECT accion FROM audit_logs ORDER BY id")
    assert [fila.accion for fila in acciones] == ["login_exitoso", "logout"]
