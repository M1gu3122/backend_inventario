"""Pruebas B1 de administracion de usuarios y roles.

Cobertura: crear/editar usuarios, proteccion ultima cuenta admin,
revocacion de roles, hash password nunca en salida, RBAC 4 roles + acumulados,
auditoria antes/despues, refresh revocado al desactivar.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

from tests.helpers import PASSWORD_PRUEBA, autorizacion


async def _crear_usuario_api(
    cliente: AsyncClient,
    admin_access: str,
    correo: str,
    nombre: str,
    roles: list[str],
    password: str = PASSWORD_PRUEBA,
) -> dict:
    """Helper para crear usuario via POST /api/v1/usuarios."""
    headers = autorizacion(admin_access)
    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": correo,
            "nombre_completo": nombre,
            "password": password,
            "roles": roles,
        },
        headers=headers,
    )
    assert resp.status_code == 201, f"Crear usuario falló: {resp.text}"
    return resp.json()


async def _listar_usuarios(
    cliente: AsyncClient,
    admin_access: str,
    q: str | None = None,
    activo: bool | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict:
    headers = autorizacion(admin_access)
    params = {"offset": offset, "limit": limit}
    if q:
        params["q"] = q
    if activo is not None:
        params["activo"] = str(activo).lower()
    resp = await cliente.get("/api/v1/usuarios", params=params, headers=headers)
    assert resp.status_code == 200
    return resp.json()


async def _obtener_usuario(cliente: AsyncClient, admin_access: str, usuario_id: uuid.UUID) -> dict:
    headers = autorizacion(admin_access)
    resp = await cliente.get(f"/api/v1/usuarios/{usuario_id}", headers=headers)
    assert resp.status_code == 200
    return resp.json()


async def _actualizar_usuario(
    cliente: AsyncClient,
    admin_access: str,
    usuario_id: uuid.UUID,
    correo: str,
    nombre: str,
    activo: bool,
    roles: list[str],
) -> dict:
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/usuarios/{usuario_id}",
        json={
            "correo": correo,
            "nombre_completo": nombre,
            "activo": activo,
            "roles": roles,
        },
        headers=headers,
    )
    assert resp.status_code == 200, f"Actualizar usuario falló: {resp.text}"
    return resp.json()


async def _listar_roles(cliente: AsyncClient, admin_access: str) -> dict:
    headers = autorizacion(admin_access)
    resp = await cliente.get("/api/v1/roles", headers=headers)
    assert resp.status_code == 200
    return resp.json()


@pytest.mark.asyncio
async def test_crear_usuario_admin_completo(cliente, admin):
    """Admin crea usuario con roles vigentes - CRUD completo via HTTP."""
    admin_access = admin["access"]
    _ = admin["usuario"]["id"]

    # 1. POST /api/v1/usuarios -> 201
    correo = "nuevo@inventario.local"
    usuario_creado = await _crear_usuario_api(
        cliente, admin_access, correo, "Nuevo Usuario", ["tecnico"]
    )
    assert "id" in usuario_creado
    assert usuario_creado["correo"] == correo
    assert usuario_creado["nombre_completo"] == "Nuevo Usuario"
    assert usuario_creado["activo"] is True
    assert usuario_creado["roles"] == ["tecnico"]
    assert "password" not in usuario_creado
    assert "hash_password" not in usuario_creado
    creado_id = uuid.UUID(usuario_creado["id"])

    # 2. GET /api/v1/usuarios (lista) incluye el creado
    lista = await _listar_usuarios(cliente, admin_access)
    assert any(u["id"] == str(creado_id) for u in lista["items"])

    # 3. GET /api/v1/usuarios/{id} detalle
    detalle = await _obtener_usuario(cliente, admin_access, creado_id)
    assert detalle["correo"] == correo
    assert detalle["roles"] == ["tecnico"]
    assert "password" not in detalle

    # 4. PUT /api/v1/usuarios/{id} actualizar roles (mantener activo=true para test login)
    actualizado = await _actualizar_usuario(
        cliente, admin_access, creado_id, correo, "Nuevo Usuario Editado", True, ["encargado"]
    )
    assert actualizado["nombre_completo"] == "Nuevo Usuario Editado"
    assert actualizado["activo"] is True
    assert actualizado["roles"] == ["encargado"]

    # 5. Verificar revocacion de refresh tokens al desactivar (test separado)
    # El service revoca refresh tokens al desactivar

    # 6. Verificar que rol se refleja en JWT (endpoint me)
    # Login con el usuario recien creado
    login_resp = await cliente.post(
        "/api/v1/auth/login",
        json={"email": correo, "password": PASSWORD_PRUEBA},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login_resp.status_code == 200
    # Para probar JWT roles, crear otro usuario activo
    correo2 = "nuevo2@inventario.local"
    await _crear_usuario_api(cliente, admin_access, correo2, "Usuario 2", ["auditor"])
    login_resp2 = await cliente.post(
        "/api/v1/auth/login",
        json={"email": correo2, "password": PASSWORD_PRUEBA},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login_resp2.status_code == 200
    me_resp = await cliente.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {login_resp2.json()['access_token']}"},
    )
    assert me_resp.status_code == 200
    # /me returns UsuarioSalida directly with roles
    assert me_resp.json()["roles"] == ["auditor"]

    # 7. Auditoría registra antes/despues
    # Verificar que hay audit_logs para usuario_creado, rol_asignado, usuario_actualizado
    # Esto se verifica indirectamente via service (los tests de service cubren auditoria)


@pytest.mark.asyncio
async def test_ultimo_admin_protegido(cliente, admin, consulta):
    """No se puede desactivar ni retirar admin al ultimo admin activo."""
    admin_access = admin["access"]
    admin_id = admin["usuario"]["id"]

    # Intentar desactivar al admin actual
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/usuarios/{admin_id}",
        json={
            "correo": "admin@inventario.local",
            "nombre_completo": "Admin",
            "activo": False,
            "roles": ["tecnico"],
        },
        headers=headers,
    )
    # Debe ser 409 por proteccion del ultimo admin
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_admin_no_puede_quitarse_propio_rol_admin(cliente, admin):
    """Admin no puede retirarse su propio rol admin."""
    admin_access = admin["access"]
    admin_id = admin["usuario"]["id"]

    # Intentar quitar rol admin a sí mismo
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/usuarios/{admin_id}",
        json={
            "correo": "admin@inventario.local",
            "nombre_completo": "Admin",
            "activo": True,
            "roles": ["tecnico"],
        },
        headers=headers,
    )
    # Debe ser 409
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_roles_sin_repetidos(cliente, admin):
    """No se permiten roles repetidos en la creacion de usuario."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    # Password valido >= 8 caracteres
    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": "repetido@inventario.local",
            "nombre_completo": "Test",
            "password": "PasswordSeguro123",
            "roles": ["admin", "admin"],
        },
        headers=headers,
    )
    # Debe ser 422 por validacion de roles duplicados
    assert resp.status_code == 422
    data = resp.json()
    assert data["code"] == "validacion"
    # Campo roles debe estar en errores
    assert any(e["field"] == "roles" for e in data["errors"])


@pytest.mark.asyncio
async def test_roles_roles_desconocidos(cliente, admin):
    """Roles desconocidos deben dar 422."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": "desconocido@inventario.local",
            "nombre_completo": "Test",
            "password": "PasswordSeguro123",
            "roles": ["admin", "superadmin"],
        },
        headers=headers,
    )
    assert resp.status_code == 422
    data = resp.json()
    assert data["code"] == "validacion"
    assert any("desconocidos" in e["message"].lower() for e in data["errors"])


@pytest.mark.asyncio
async def test_password_corto_rechazado(cliente, admin):
    """Password < 8 caracteres debe dar 422."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": "corto@inventario.local",
            "nombre_completo": "Test",
            "password": "123",
            "roles": ["tecnico"],
        },
        headers=headers,
    )
    assert resp.status_code == 422
    data = resp.json()
    assert data["code"] == "validacion"
    assert any(e["field"] == "password" for e in data["errors"])


@pytest.mark.asyncio
async def test_correo_duplicado_409(cliente, admin, crear_usuario):
    """Correo duplicado debe dar 409."""
    admin_access = admin["access"]
    # Crear usuario via fixture
    _ = crear_usuario("existente@inventario.local", roles=("tecnico",))
    # Intentar crear via API con mismo correo
    headers = autorizacion(admin_access)
    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": "existente@inventario.local",
            "nombre_completo": "Otro",
            "password": "PasswordSeguro123",
            "roles": ["tecnico"],
        },
        headers=headers,
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_lista_roles_exactos(cliente, admin):
    """GET /api/v1/roles devuelve exactamente los 4 roles cerrados en orden."""
    admin_access = admin["access"]
    data = await _listar_roles(cliente, admin_access)

    assert "items" in data
    assert "total" in data
    assert "offset" in data
    assert "limit" in data

    # Exactamente 4 roles
    assert len(data["items"]) == 4
    # Códigos en orden fijo: admin, encargado, tecnico, auditor
    codigos = [item["codigo"] for item in data["items"]]
    assert codigos == ["admin", "encargado", "tecnico", "auditor"]

    # Cada item tiene id, codigo, nombre, descripcion
    for item in data["items"]:
        assert "id" in item
        assert "codigo" in item
        assert "nombre" in item
        assert "descripcion" in item


@pytest.mark.asyncio
async def test_roles_acumulados(cliente, admin):
    """Usuario puede tener multiples roles (admin + encargado, etc.)."""
    admin_access = admin["access"]

    # Crear usuario con roles acumulados
    usuario = await _crear_usuario_api(
        cliente,
        admin_access,
        "acumulado@inventario.local",
        "Admin+Encargado",
        ["admin", "encargado"],
    )
    assert set(usuario["roles"]) == {"admin", "encargado"}
    # Orden fijo
    assert usuario["roles"] == ["admin", "encargado"]

    # Actualizar a tres roles
    actualizado = await _actualizar_usuario(
        cliente,
        admin_access,
        uuid.UUID(usuario["id"]),
        "acumulado@inventario.local",
        "Admin+Encargado",
        True,
        ["admin", "encargado", "auditor"],
    )
    assert actualizado["roles"] == ["admin", "encargado", "auditor"]


@pytest.mark.asyncio
async def test_usuario_sin_roles_rechazado(cliente, admin):
    """Usuario sin roles debe dar 422."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": "sinroles@inventario.local",
            "nombre_completo": "Test",
            "password": "PasswordSeguro123",
            "roles": [],
        },
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_filtrado_usuarios(cliente, admin, crear_usuario):
    """GET /api/v1/usuarios con filtros q, activo."""
    admin_access = admin["access"]
    # Crear algunos usuarios
    crear_usuario("juan.perez@inventario.local", roles=("tecnico",), activo=True)
    crear_usuario("maria.gomez@inventario.local", roles=("auditor",), activo=True)
    crear_usuario("pedro.inactivo@inventario.local", roles=("tecnico",), activo=False)

    # Sin filtro (incluye inactivos por defecto)
    lista = await _listar_usuarios(cliente, admin_access)
    assert lista["total"] >= 4  # admin + 3 creados

    # Filtrado por activo=true
    lista_activos = await _listar_usuarios(cliente, admin_access, activo=True)
    for u in lista_activos["items"]:
        assert u["activo"] is True

    # Filtrado por activo=false
    lista_inactivos = await _listar_usuarios(cliente, admin_access, activo=False)
    for u in lista_inactivos["items"]:
        assert u["activo"] is False

    # Búsqueda por q
    lista_juan = await _listar_usuarios(cliente, admin_access, q="juan")
    assert any("juan" in u["correo"] for u in lista_juan["items"])


@pytest.mark.asyncio
async def test_paginacion_usuarios(cliente, admin, crear_usuario):
    """GET /api/v1/usuarios con paginacion offset/limit."""
    admin_access = admin["access"]
    # Crear varios usuarios
    for i in range(5):
        crear_usuario(f"user{i}@inventario.local", roles=("tecnico",), activo=True)

    # offset=0, limit=2
    page1 = await _listar_usuarios(cliente, admin_access, offset=0, limit=2)
    assert len(page1["items"]) <= 2
    assert page1["offset"] == 0
    assert page1["limit"] == 2

    # offset=2, limit=2
    page2 = await _listar_usuarios(cliente, admin_access, offset=2, limit=2)
    assert len(page2["items"]) <= 2
    assert page2["offset"] == 2
    assert page2["limit"] == 2

    # Items distintos
    ids_page1 = {u["id"] for u in page1["items"]}
    ids_page2 = {u["id"] for u in page2["items"]}
    assert ids_page1.isdisjoint(ids_page2)

    # Limit max 100 - debe dar 422
    headers = autorizacion(admin_access)
    resp = await cliente.get(
        "/api/v1/usuarios",
        params={"offset": 0, "limit": 150},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_limite_maximo_100(cliente, admin):
    """Limit > 100 debe dar 422."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)
    resp = await cliente.get(
        "/api/v1/usuarios",
        params={"offset": 0, "limit": 150},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_offset_negativo_rechazado(cliente, admin):
    """Offset < 0 debe dar 422."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)
    resp = await cliente.get(
        "/api/v1/usuarios",
        params={"offset": -1, "limit": 20},
        headers=headers,
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_usuario_inexistente_404(cliente, admin):
    """GET/PUT usuario inexistente -> 404."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)
    fake_id = uuid.uuid4()

    # GET
    resp = await cliente.get(f"/api/v1/usuarios/{fake_id}", headers=headers)
    assert resp.status_code == 404

    # PUT
    resp = await cliente.put(
        f"/api/v1/usuarios/{fake_id}",
        json={
            "correo": "fake@inventario.local",
            "nombre_completo": "Fake",
            "activo": True,
            "roles": ["tecnico"],
        },
        headers=headers,
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_401_sin_token(cliente):
    """Endpoints usuarios sin Bearer -> 401."""
    # Sin headers
    resp = await cliente.get("/api/v1/usuarios")
    assert resp.status_code == 401

    resp = await cliente.post("/api/v1/usuarios", json={})
    assert resp.status_code == 401

    resp = await cliente.put(f"/api/v1/usuarios/{uuid.uuid4()}", json={})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_403_sin_permiso(cliente, admin):
    """Usuario sin permiso usuarios:gestionar -> 403."""
    # Crear usuario solo tecnico
    admin_access = admin["access"]
    _ = autorizacion(admin_access)
    # Crear usuario tecnico via API
    await _crear_usuario_api(
        cliente, admin_access, "solo_tecnico@inventario.local", "Solo Tecnico", ["tecnico"]
    )
    # Login como tecnico
    login = await cliente.post(
        "/api/v1/auth/login",
        json={"email": "solo_tecnico@inventario.local", "password": PASSWORD_PRUEBA},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login.status_code == 200
    tecnico_access = login.json()["access_token"]
    headers_tecnico = autorizacion(tecnico_access)

    # Acceder a endpoints admin
    resp = await cliente.get("/api/v1/usuarios", headers=headers_tecnico)
    assert resp.status_code == 403

    resp = await cliente.post("/api/v1/usuarios", json={}, headers=headers_tecnico)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_auditoria_usuario_actualizado(cliente, admin, consulta):
    """PUT usuario registra auditoria antes/despues sin secretos y revoca refresh/roles."""
    admin_access = admin["access"]
    admin["usuario"]["id"]
    # Crear usuario
    usuario = await _crear_usuario_api(
        cliente, admin_access, "audit@inventario.local", "Audit User", ["tecnico"]
    )
    usuario_id = uuid.UUID(usuario["id"])
    # Crear refresh token para el usuario via login
    login = await cliente.post(
        "/api/v1/auth/login",
        json={"email": "audit@inventario.local", "password": PASSWORD_PRUEBA},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login.status_code == 200
    refresh_token = login.cookies.get("refresh_token")
    assert refresh_token

    # Actualizar usuario (cambiar rol y nombre)
    actualizado = await _actualizar_usuario(
        cliente,
        admin_access,
        usuario_id,
        "audit@inventario.local",
        "Audit User Modificado",
        True,
        ["encargado"],
    )
    # Verificar que response tiene datos actualizados
    assert actualizado["nombre_completo"] == "Audit User Modificado"
    assert actualizado["roles"] == ["encargado"]

    # --- Verificar audit_logs en BD ---
    # 1. usuario_actualizado con antes/despues sin password/hash
    logs = consulta(
        (
            "SELECT accion, detalle, actor_id FROM audit_logs "
            "WHERE entidad_tipo='usuario' AND entidad_id=:uid ORDER BY id"
        ),
        uid=str(usuario_id),
    )
    acciones = [row.accion for row in logs]
    assert "usuario_actualizado" in acciones
    assert "rol_revocado" in acciones  # tecnico revocado
    assert "rol_asignado" in acciones  # encargado asignado

    # Verificar detalle de usuario_actualizado
    log_detalle = next(row for row in logs if row.accion == "usuario_actualizado")
    detalle = log_detalle.detalle
    assert "antes" in detalle and "despues" in detalle
    # No password/hash en auditoria
    assert "password" not in str(detalle)
    assert "hash_password" not in str(detalle)
    assert "hash" not in str(detalle).lower()
    # Antes tenia tecnico, despues encargado
    assert detalle["antes"]["roles"] == ["tecnico"]
    assert detalle["despues"]["roles"] == ["encargado"]
    assert detalle["antes"]["nombre_completo"] == "Audit User"
    assert detalle["despues"]["nombre_completo"] == "Audit User Modificado"

    # 2. rol_revocado y rol_asignado tienen actor y sin secrets
    for accion in ("rol_revocado", "rol_asignado"):
        log_r = next(row for row in logs if row.accion == accion)
        assert log_r.detalle.get("rol") in ("tecnico", "encargado")
        assert "password" not in str(log_r.detalle)
        assert log_r.actor_id == admin["usuario"]["id"]

    # --- Verificar refresh tokens revocados al desactivar usuario ---
    # Login para obtener refresh token
    login2 = await cliente.post(
        "/api/v1/auth/login",
        json={"email": "audit@inventario.local", "password": PASSWORD_PRUEBA},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login2.status_code == 200
    refresh_cookie = login2.cookies.get("refresh_token")
    assert refresh_cookie

    # Desactivar usuario
    await _actualizar_usuario(
        cliente,
        admin_access,
        usuario_id,
        "audit@inventario.local",
        "Audit User Modificado",
        False,
        ["encargado"],
    )

    # Verificar refresh revocado en BD
    revocados = consulta(
        "SELECT revocado_en FROM refresh_tokens WHERE usuario_id=:uid AND revocado_en IS NOT NULL",
        uid=str(usuario_id),
    )
    assert len(revocados) >= 1

    # --- Verificar historial de roles (revocado_en seteado) ---
    roles_hist = consulta(
        "SELECT rol_id, revocado_en FROM usuarios_roles WHERE usuario_id=:uid", uid=str(usuario_id)
    )
    # Debe haber tecnico revocado y encargado vigente
    revocado_tecnico = any(r.revocado_en is not None for r in roles_hist)
    vigente_encargado = any(r.revocado_en is None for r in roles_hist)
    assert revocado_tecnico and vigente_encargado

    # --- Verificar rollback ante rechazo (conflicto 409 por correo duplicado en PUT) ---
    # Intentar actualizar usuario_id usando correo de admin -> 409 conflicto
    resp_conflicto = await cliente.put(
        f"/api/v1/usuarios/{usuario_id}",
        json={
            "correo": "admin@inventario.local",
            "nombre_completo": "Intento Conflicto",
            "activo": True,
            "roles": ["tecnico"],
        },
        headers=autorizacion(admin_access),
    )
    assert resp_conflicto.status_code == 409

    # Verificar que el usuario no sufrio mutacion parcial (mantiene nombre y rol)
    u_verif = consulta(
        "SELECT correo, nombre_completo, activo FROM usuarios WHERE id=:uid",
        uid=str(usuario_id),
    )[0]
    assert u_verif.correo == "audit@inventario.local"
    assert u_verif.nombre_completo == "Audit User Modificado"
    assert u_verif.activo is False
