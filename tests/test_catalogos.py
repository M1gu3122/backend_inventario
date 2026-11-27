"""Pruebas HTTP B1 para catálogos: sedes, areas, ubicaciones, empleados y categorias.

Cobertura: CRUD real via HTTP, paginación, filtros, unicidad case-insensitive,
jerarquías activas, referencias inexistentes/inactivas 409, inactivar/mover padre 409,
RBAC 4 roles lectura / solo admin escritura, RFC7807.
"""

from __future__ import annotations

import pytest

from tests.helpers import PASSWORD_PRUEBA, autorizacion

# ===================== Helpers HTTP =====================


async def _crear_sede_http(cliente, admin_access, codigo, nombre, direccion=None):
    headers = autorizacion(admin_access)
    resp = await cliente.post(
        "/api/v1/sedes",
        json={"codigo": codigo, "nombre": nombre, "direccion": direccion},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _crear_area_http(cliente, admin_access, sede_id, codigo, nombre):
    headers = autorizacion(admin_access)
    resp = await cliente.post(
        "/api/v1/areas",
        json={"sede_id": sede_id, "codigo": codigo, "nombre": nombre},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _crear_ubicacion_http(cliente, admin_access, area_id, codigo, nombre):
    headers = autorizacion(admin_access)
    resp = await cliente.post(
        "/api/v1/ubicaciones",
        json={"area_id": area_id, "codigo": codigo, "nombre": nombre},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _crear_empleado_http(
    cliente, admin_access, ubicacion_id, documento, nombre_completo, cargo, correo=None
):
    headers = autorizacion(admin_access)
    payload = {
        "documento": documento,
        "nombre_completo": nombre_completo,
        "ubicacion_id": ubicacion_id,
        "cargo": cargo,
    }
    if correo is not None:
        payload["correo"] = correo
    resp = await cliente.post("/api/v1/empleados", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _crear_categoria_http(cliente, admin_access, codigo, nombre, esquema_campos=None):
    headers = autorizacion(admin_access)
    payload = {"codigo": codigo, "nombre": nombre}
    if esquema_campos is not None:
        payload["esquema_campos"] = esquema_campos
    resp = await cliente.post("/api/v1/categorias", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _listar(cliente, admin_access, recurso, params=None):
    headers = autorizacion(admin_access)
    resp = await cliente.get(f"/api/v1/{recurso}", params=params or {}, headers=headers)
    assert resp.status_code == 200
    return resp.json()


async def _obtener(cliente, admin_access, recurso, id_):
    headers = autorizacion(admin_access)
    resp = await cliente.get(f"/api/v1/{recurso}/{id_}", headers=headers)
    assert resp.status_code == 200
    return resp.json()


async def _actualizar(cliente, admin_access, recurso, id_, payload):
    headers = autorizacion(admin_access)
    resp = await cliente.put(f"/api/v1/{recurso}/{id_}", json=payload, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _crear_usuario_con_rol(cliente, admin_access, correo, nombre, roles):
    """Helper para crear usuario técnico/encargado/auditor via seed o API admin."""
    headers = autorizacion(admin_access)
    # Usar endpoint admin para crear usuarios
    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": correo,
            "nombre_completo": nombre,
            "password": PASSWORD_PRUEBA,
            "roles": roles,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    login_resp = await cliente.post(
        "/api/v1/auth/login",
        json={"email": correo, "password": PASSWORD_PRUEBA},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login_resp.status_code == 200
    return login_resp.json()["access_token"]


# ===================== Sedes =====================


@pytest.mark.asyncio
async def test_sedes_crud_real_http(cliente, admin):
    """CRUD completo de sedes con POST/GET/PUT real via HTTP."""
    admin_access = admin["access"]

    # POST -> 201
    creado = await _crear_sede_http(cliente, admin_access, "SED-POST", "Sede Post", "Dir Post")
    id_sede = creado["id"]
    assert creado["codigo"] == "SED-POST"
    assert creado["nombre"] == "Sede Post"
    assert creado["direccion"] == "Dir Post"
    assert creado["activa"] is True

    # GET listado incluye la creada
    lista = await _listar(cliente, admin_access, "sedes")
    assert any(s["id"] == id_sede for s in lista["items"])

    # GET individual
    detalle = await _obtener(cliente, admin_access, "sedes", id_sede)
    assert detalle["nombre"] == "Sede Post"

    # PUT actualizar
    actualizada = await _actualizar(
        cliente,
        admin_access,
        "sedes",
        id_sede,
        {
            "codigo": "SED-ACT",
            "nombre": "Sede Actualizada",
            "direccion": "Dir Nueva",
            "activa": False,
        },
    )
    assert actualizada["nombre"] == "Sede Actualizada"
    assert actualizada["activa"] is False


@pytest.mark.asyncio
async def test_sedes_filtros_paginacion(cliente, admin):
    """GET sedes con filtros q, activo, paginación offset/limit."""
    admin_access = admin["access"]

    # Crear varias sedes
    await _crear_sede_http(cliente, admin_access, "SED-UNO", "Sede Uno", "Dir 1")
    await _crear_sede_http(cliente, admin_access, "SED-DOS", "Sede Dos", "Dir 2")
    await _crear_sede_http(cliente, admin_access, "SED-TRES", "Otra Tres", "Dir 3")

    # Sin filtro
    lista = await _listar(cliente, admin_access, "sedes")
    assert len(lista["items"]) >= 3

    # Filtro q (case-insensitive)
    filtro_q = await _listar(cliente, admin_access, "sedes", {"q": "uno"})
    assert len(filtro_q["items"]) >= 1
    assert any("UNO" in s["codigo"] or "Uno" in s["nombre"] for s in filtro_q["items"])

    # Filtro activo=true
    activos = await _listar(cliente, admin_access, "sedes", {"activo": "true"})
    assert all(s["activa"] is True for s in activos["items"])

    # Filtro activo=false
    # Una sede inactiva
    await _actualizar(
        cliente,
        admin_access,
        "sedes",
        lista["items"][-1]["id"],
        {"codigo": "SED-INA", "nombre": "Inactiva", "direccion": "Dir", "activa": False},
    )
    inactivos = await _listar(cliente, admin_access, "sedes", {"activo": "false"})
    assert len(inactivos["items"]) >= 1
    assert all(s["activa"] is False for s in inactivos["items"])

    # Paginación offset/limit
    page1 = await _listar(cliente, admin_access, "sedes", {"offset": 0, "limit": 2})
    assert len(page1["items"]) <= 2
    page2 = await _listar(cliente, admin_access, "sedes", {"offset": 2, "limit": 2})
    assert len(page2["items"]) <= 2
    ids_p1 = {s["id"] for s in page1["items"]}
    ids_p2 = {s["id"] for s in page2["items"]}
    assert ids_p1.isdisjoint(ids_p2)

    # Limit > 100 -> 422
    headers = autorizacion(admin_access)
    resp = await cliente.get("/api/v1/sedes", params={"offset": 0, "limit": 150}, headers=headers)
    assert resp.status_code == 422

    # Offset negativo -> 422
    resp = await cliente.get("/api/v1/sedes", params={"offset": -1, "limit": 20}, headers=headers)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_sedes_unicidad_case_insensitive_409(cliente, admin):
    """Unicidad case-insensitive de código de sede -> 409."""
    admin_access = admin["access"]
    await _crear_sede_http(cliente, admin_access, "SED-UNICA", "Sede Unica", "Dir 1")

    # Intentar crear con distinto case
    headers = autorizacion(admin_access)
    resp = await cliente.post(
        "/api/v1/sedes",
        json={"codigo": "sed-unica", "nombre": "Otra", "direccion": "Dir 2"},
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "conflicto"


@pytest.mark.asyncio
async def test_sedes_inactivar_con_areas_activas_409(cliente, admin):
    """Inactivar sede con areas activas -> 409."""
    admin_access = admin["access"]
    sede = await _crear_sede_http(cliente, admin_access, "SED-PADRE", "Padre", "Dir")
    await _crear_area_http(cliente, admin_access, sede["id"], "AREA-HIJO", "Area Hijo")

    # Intentar inactivar sede
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/sedes/{sede['id']}",
        json={"codigo": "SED-PADRE", "nombre": "Padre", "direccion": "Dir", "activa": False},
        headers=headers,
    )
    assert resp.status_code == 409


# ===================== Areas =====================


@pytest.mark.asyncio
async def test_areas_crud(cliente, admin, crear_sede, crear_area):
    """CRUD de áreas con validación de jerarquía."""
    # Crear sede real usando fixture sync (sin await)
    sede = crear_sede(codigo="S", nombre="Sede Test", direccion="Dir Test")
    id_sede = sede["id"]

    # Crear área usando fixture sync (sin await), passing sede id
    # Fixture solo padre, la operación de creación se verifica por HTTP POST abajo
    area = crear_area(sede_id=id_sede, codigo="A", nombre="Area Prueba")

    # Usar el fixture admin ya autenticado - NO hacer login adicional
    # admin retorna dict con access/refresh, NO headers
    headers = autorizacion(admin["access"])

    # Listar áreas
    resp = await cliente.get("/api/v1/areas", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert any(a["codigo"] == "A" for a in data["items"])

    # Obtener individual
    resp = await cliente.get(f"/api/v1/areas/{area['id']}", headers=headers)
    assert resp.status_code == 200

    # Verificar que el área se crea también por POST HTTP
    # (el fixture solo establece el padre, la operación de API es POST)
    crear_resp = await cliente.post(
        "/api/v1/areas",
        json={"sede_id": str(id_sede), "codigo": "A-POST", "nombre": "Area Post HTTP"},
        headers=headers,
    )
    assert crear_resp.status_code == 201, crear_resp.text

    # Actualizar área (PUT debe incluir todos los editables)
    resp = await cliente.put(
        f"/api/v1/areas/{area['id']}",
        json={
            "sede_id": str(id_sede),
            "codigo": "A-ACT",
            "nombre": "Area Actualizada",
            "activa": False,
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["nombre"] == "Area Actualizada"
    assert resp.json()["activa"] is False


@pytest.mark.asyncio
async def test_areas_jerarquia_activa_requerida_409(cliente, admin):
    """Crear area con sede_id inexistente o inactiva -> 409."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    # Sede inexistente
    resp = await cliente.post(
        "/api/v1/areas",
        json={
            "sede_id": "00000000-0000-0000-0000-000000000000",
            "codigo": "A-ERR",
            "nombre": "Error",
        },
        headers=headers,
    )
    assert resp.status_code == 409

    # Sede existente pero inactiva
    sede_inactiva = await _crear_sede_http(cliente, admin_access, "SED-INA", "Inactiva", "Dir")
    await _actualizar(
        cliente,
        admin_access,
        "sedes",
        sede_inactiva["id"],
        {"codigo": "SED-INA", "nombre": "Inactiva", "direccion": "Dir", "activa": False},
    )
    resp = await cliente.post(
        "/api/v1/areas",
        json={"sede_id": sede_inactiva["id"], "codigo": "A-ERR2", "nombre": "Error2"},
        headers=headers,
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_areas_filtrado_por_sede_id(cliente, admin):
    """GET areas con filtro sede_id."""
    admin_access = admin["access"]
    sede1 = await _crear_sede_http(cliente, admin_access, "SED-F1", "Sede 1", "Dir")
    sede2 = await _crear_sede_http(cliente, admin_access, "SED-F2", "Sede 2", "Dir")
    await _crear_area_http(cliente, admin_access, sede1["id"], "A-SEDE1", "Area Sede 1")
    await _crear_area_http(cliente, admin_access, sede2["id"], "A-SEDE2", "Area Sede 2")

    # Filtrar por sede1
    areas_sede1 = await _listar(cliente, admin_access, "areas", {"sede_id": str(sede1["id"])})
    assert len(areas_sede1["items"]) >= 1
    assert all(a["sede_id"] == str(sede1["id"]) for a in areas_sede1["items"])


# ===================== Ubicaciones =====================


@pytest.mark.asyncio
async def test_ubicaciones_crud_real_http(cliente, admin):
    """CRUD completo de ubicaciones con POST/GET/PUT real via HTTP."""
    admin_access = admin["access"]
    sede = await _crear_sede_http(cliente, admin_access, "SED-UBI", "Sede Ubi", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "AREA-UBI", "Area Ubi")

    # POST -> 201
    ubi = await _crear_ubicacion_http(
        cliente, admin_access, area["id"], "UBI-POST", "Ubicacion Post"
    )
    id_ubi = ubi["id"]
    assert ubi["codigo"] == "UBI-POST"
    assert ubi["nombre"] == "Ubicacion Post"
    assert ubi["activa"] is True

    # GET listado
    lista = await _listar(cliente, admin_access, "ubicaciones")
    assert any(u["id"] == id_ubi for u in lista["items"])

    # GET individual
    detalle = await _obtener(cliente, admin_access, "ubicaciones", id_ubi)
    assert detalle["nombre"] == "Ubicacion Post"

    # PUT actualizar
    actualizada = await _actualizar(
        cliente,
        admin_access,
        "ubicaciones",
        id_ubi,
        {
            "area_id": area["id"],
            "codigo": "UBI-ACT",
            "nombre": "Ubicacion Actualizada",
            "activa": False,
        },
    )
    assert actualizada["nombre"] == "Ubicacion Actualizada"
    assert actualizada["activa"] is False


@pytest.mark.asyncio
async def test_ubicaciones_jerarquia_activa_requerida_409(cliente, admin):
    """Crear ubicacion con area_id inexistente o inactiva -> 409."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    # Area inexistente
    resp = await cliente.post(
        "/api/v1/ubicaciones",
        json={
            "area_id": "00000000-0000-0000-0000-000000000000",
            "codigo": "U-ERR",
            "nombre": "Error",
        },
        headers=headers,
    )
    assert resp.status_code == 409

    # Area existente pero inactiva
    sede = await _crear_sede_http(cliente, admin_access, "SED-UBI2", "Sede Ubi2", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "AREA-INA", "Area Inactiva")
    await _actualizar(
        cliente,
        admin_access,
        "areas",
        area["id"],
        {"sede_id": sede["id"], "codigo": "AREA-INA", "nombre": "Area Inactiva", "activa": False},
    )
    resp = await cliente.post(
        "/api/v1/ubicaciones",
        json={"area_id": area["id"], "codigo": "U-ERR2", "nombre": "Error2"},
        headers=headers,
    )
    assert resp.status_code == 409


# ===================== Empleados =====================


@pytest.mark.asyncio
async def test_empleados_crud_real_http(cliente, admin):
    """CRUD completo de empleados con POST/GET/PUT real via HTTP."""
    admin_access = admin["access"]
    sede = await _crear_sede_http(cliente, admin_access, "SED-EMP", "Sede Emp", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "AREA-EMP", "Area Emp")
    ubicacion = await _crear_ubicacion_http(
        cliente, admin_access, area["id"], "UBI-EMP", "Ubicacion Emp"
    )

    # POST -> 201
    empleado = await _crear_empleado_http(
        cliente,
        admin_access,
        ubicacion["id"],
        "EMP-POST",
        "Empleado Post",
        "Cargo Post",
        "emp@test.local",
    )
    id_emp = empleado["id"]
    assert empleado["documento"] == "EMP-POST"
    assert empleado["nombre_completo"] == "Empleado Post"
    assert empleado["correo"] == "emp@test.local"
    assert empleado["activo"] is True

    # GET listado
    lista = await _listar(cliente, admin_access, "empleados")
    assert any(e["id"] == id_emp for e in lista["items"])

    # GET individual
    detalle = await _obtener(cliente, admin_access, "empleados", id_emp)
    assert detalle["nombre_completo"] == "Empleado Post"

    # PUT actualizar
    actualizado = await _actualizar(
        cliente,
        admin_access,
        "empleados",
        id_emp,
        {
            "documento": "EMP-POST",
            "nombre_completo": "Empleado Actualizado",
            "ubicacion_id": ubicacion["id"],
            "cargo": "Cargo Actualizado",
            "correo": "nuevo@test.local",
            "activo": False,
        },
    )
    assert actualizado["nombre_completo"] == "Empleado Actualizado"
    assert actualizado["activo"] is False


@pytest.mark.asyncio
async def test_empleados_correo_vacio_es_null(cliente, admin):
    """Correo vacío en empleado se normaliza a null."""
    admin_access = admin["access"]
    sede = await _crear_sede_http(cliente, admin_access, "SED-EMP2", "Sede Emp2", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "AREA-EMP2", "Area Emp2")
    ubicacion = await _crear_ubicacion_http(
        cliente, admin_access, area["id"], "UBI-EMP2", "Ubicacion Emp2"
    )

    # Sin correo
    empleado = await _crear_empleado_http(
        cliente, admin_access, ubicacion["id"], "EMP-NOCORREO", "Sin Correo", "Cargo"
    )
    # El campo correo debe ser null
    assert empleado["correo"] is None

    # Con correo
    empleado2 = await _crear_empleado_http(
        cliente,
        admin_access,
        ubicacion["id"],
        "EMP-CONCORREO",
        "Con Correo",
        "Cargo",
        "correo@test.local",
    )
    assert empleado2["correo"] == "correo@test.local"


@pytest.mark.asyncio
async def test_empleados_ubicacion_inexistente_inactiva_409(cliente, admin):
    """Crear empleado con ubicacion_id inexistente o inactiva -> 409."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    # Ubicación inexistente
    resp = await cliente.post(
        "/api/v1/empleados",
        json={
            "documento": "EMP-ERR",
            "nombre_completo": "Error",
            "ubicacion_id": "00000000-0000-0000-0000-000000000000",
            "cargo": "Cargo",
        },
        headers=headers,
    )
    assert resp.status_code == 409

    # Ubicación existente pero inactiva
    sede = await _crear_sede_http(cliente, admin_access, "SED-EMP3", "Sede Emp3", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "AREA-EMP3", "Area Emp3")
    ubicacion = await _crear_ubicacion_http(
        cliente, admin_access, area["id"], "UBI-INA", "Ubicacion Inactiva"
    )
    await _actualizar(
        cliente,
        admin_access,
        "ubicaciones",
        ubicacion["id"],
        {"area_id": area["id"], "codigo": "UBI-INA", "nombre": "Inactiva", "activa": False},
    )
    resp = await cliente.post(
        "/api/v1/empleados",
        json={
            "documento": "EMP-ERR2",
            "nombre_completo": "Error2",
            "ubicacion_id": ubicacion["id"],
            "cargo": "Cargo",
        },
        headers=headers,
    )
    assert resp.status_code == 409


# ===================== Categorias =====================


@pytest.mark.asyncio
async def test_categorias_crud_real_http(cliente, admin):
    """CRUD completo de categorias con POST/GET/PUT real via HTTP."""
    admin_access = admin["access"]

    # POST -> 201
    cat = await _crear_categoria_http(
        cliente,
        admin_access,
        "POST",
        "Categoria Post",
        {"ram_gb": {"tipo": "numero", "requerido": True}},
    )
    id_cat = cat["id"]
    assert cat["codigo"] == "POST"
    assert cat["nombre"] == "Categoria Post"
    assert cat["esquema_campos"]["ram_gb"]["tipo"] == "numero"
    assert cat["activa"] is True

    # GET listado
    lista = await _listar(cliente, admin_access, "categorias")
    assert any(c["id"] == id_cat for c in lista["items"])

    # GET individual
    detalle = await _obtener(cliente, admin_access, "categorias", id_cat)
    assert detalle["nombre"] == "Categoria Post"

    # PUT actualizar
    actualizada = await _actualizar(
        cliente,
        admin_access,
        "categorias",
        id_cat,
        {
            "codigo": "POST",
            "nombre": "Categoria Actualizada",
            "esquema_campos": {},
            "activa": False,
        },
    )
    assert actualizada["nombre"] == "Categoria Actualizada"
    assert actualizada["activa"] is False


@pytest.mark.asyncio
async def test_categorias_codigo_alfa_unico_case_insensitive(cliente, admin):
    """Código categoría solo A-Z, unicidad case-insensitive -> 409."""
    admin_access = admin["access"]
    await _crear_categoria_http(cliente, admin_access, "ABC", "Categoria ABC")

    headers = autorizacion(admin_access)
    # Distinto case
    resp = await cliente.post(
        "/api/v1/categorias",
        json={"codigo": "abc", "nombre": "Otra"},
        headers=headers,
    )
    assert resp.status_code == 409

    # Caracteres no A-Z
    resp = await cliente.post(
        "/api/v1/categorias",
        json={"codigo": "A1", "nombre": "Invalido"},
        headers=headers,
    )
    assert resp.status_code == 422
    assert any(e["field"] == "codigo" for e in resp.json()["errors"])


# ===================== RBAC =====================


@pytest.mark.asyncio
async def test_roles_lectura_catalogo_cuatro_roles(cliente, admin):
    """GET colecciones permitido a 4 roles TI."""
    admin_access = admin["access"]

    # Crear usuarios con cada rol
    tecnico_access = await _crear_usuario_con_rol(
        cliente, admin_access, "tecnico@test.local", "Tecnico", ["tecnico"]
    )
    encargado_access = await _crear_usuario_con_rol(
        cliente, admin_access, "encargado@test.local", "Encargado", ["encargado"]
    )
    auditor_access = await _crear_usuario_con_rol(
        cliente, admin_access, "auditor@test.local", "Auditor", ["auditor"]
    )

    # Crear una sede para probar
    await _crear_sede_http(cliente, admin_access, "SED-RBAC", "Sede RBAC", "Dir")

    # Cada rol puede listar
    for access in [tecnico_access, encargado_access, auditor_access]:
        lista = await _listar(cliente, access, "sedes")
        assert len(lista["items"]) >= 1

    # Admin también
    lista_admin = await _listar(cliente, admin_access, "sedes")
    assert len(lista_admin["items"]) >= 1


@pytest.mark.asyncio
async def test_escritura_catalogo_solo_admin(cliente, admin):
    """POST/PUT solo admin -> 403 para otros roles."""
    admin_access = admin["access"]

    # Crear usuario tecnico
    tecnico_access = await _crear_usuario_con_rol(
        cliente, admin_access, "tecnico2@test.local", "Tecnico2", ["tecnico"]
    )

    # POST sede como tecnico -> 403
    headers = autorizacion(tecnico_access)
    resp = await cliente.post(
        "/api/v1/sedes",
        json={"codigo": "SED-403", "nombre": "No Deberia", "direccion": "Dir"},
        headers=headers,
    )
    assert resp.status_code == 403

    # PUT area como tecnico -> 403
    sede = await _crear_sede_http(cliente, admin_access, "SED-403", "Sede 403", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "A-EXISTE", "Existente")
    resp = await cliente.put(
        f"/api/v1/areas/{area['id']}",
        json={"sede_id": sede["id"], "codigo": "A-403", "nombre": "No Deberia", "activa": True},
        headers=headers,
    )
    assert resp.status_code == 403

    # Admin sí puede
    _ = await _crear_sede_http(cliente, admin_access, "SED-ADM", "Admin Si", "Dir")


# ===================== 404 =====================


@pytest.mark.asyncio
async def test_404_recurso_inexistente(cliente, admin):
    """GET/PUT recurso inexistente -> 404."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)
    fake_id = "00000000-0000-0000-0000-000000000000"

    # Crear jerarquía real para probar 404 en recursos dependientes
    sede = await _crear_sede_http(cliente, admin_access, "SED-404", "Sede 404", "Dir")
    area = await _crear_area_http(cliente, admin_access, sede["id"], "A-404", "Area 404")
    ubicacion = await _crear_ubicacion_http(
        cliente, admin_access, area["id"], "U-404", "Ubicacion 404"
    )

    # Test GET 404 para todos
    for recurso in ["sedes", "areas", "ubicaciones", "empleados", "categorias"]:
        resp = await cliente.get(f"/api/v1/{recurso}/{fake_id}", headers=headers)
        assert resp.status_code == 404

    # Test PUT 404 - usar padres válidos pero ID inexistente
    # sedes (no tiene padre)
    resp = await cliente.put(
        f"/api/v1/sedes/{fake_id}",
        json={"codigo": "X", "nombre": "X", "direccion": "X", "activa": True},
        headers=headers,
    )
    assert resp.status_code == 404

    # areas - sede válida
    resp = await cliente.put(
        f"/api/v1/areas/{fake_id}",
        json={"sede_id": str(sede["id"]), "codigo": "X", "nombre": "X", "activa": True},
        headers=headers,
    )
    assert resp.status_code == 404

    # ubicaciones - area válida
    resp = await cliente.put(
        f"/api/v1/ubicaciones/{fake_id}",
        json={"area_id": str(area["id"]), "codigo": "X", "nombre": "X", "activa": True},
        headers=headers,
    )
    assert resp.status_code == 404

    # empleados - ubicacion válida
    resp = await cliente.put(
        f"/api/v1/empleados/{fake_id}",
        json={
            "documento": "X",
            "nombre_completo": "X",
            "ubicacion_id": str(ubicacion["id"]),
            "cargo": "X",
            "correo": None,
            "activo": True,
        },
        headers=headers,
    )
    assert resp.status_code == 404

    # categorias - sin padre
    resp = await cliente.put(
        f"/api/v1/categorias/{fake_id}",
        json={"codigo": "X", "nombre": "X", "esquema_campos": {}, "activa": True},
        headers=headers,
    )
    assert resp.status_code == 404


# ===================== Cambio padre conflictivo =====================


@pytest.mark.asyncio
async def test_cambio_padre_conflictivo_409(cliente, admin):
    """Cambio de padre con hijos activos -> 409 (no se puede mover jerarquias con hijos activos)."""
    admin_access = admin["access"]

    # Crear jerarquia: sede -> area -> ubicacion -> empleado
    sede1 = await _crear_sede_http(cliente, admin_access, "SED-PA", "Sede Padre A", "Dir A")
    area1 = await _crear_area_http(cliente, admin_access, sede1["id"], "AREA-PA", "Area A")
    ubicacion1 = await _crear_ubicacion_http(
        cliente, admin_access, area1["id"], "UBI-PA", "Ubicacion A"
    )
    _ = await _crear_empleado_http(
        cliente, admin_access, ubicacion1["id"], "EMP-ACT", "Empleado Activo", "Cargo"
    )

    # Crear segunda sede
    sede2 = await _crear_sede_http(cliente, admin_access, "SED-PB", "Sede Padre B", "Dir B")

    # Intentar mover area1 a sede2 (tiene ubicacion activa, que tiene empleado activo)
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/areas/{area1['id']}",
        json={
            "sede_id": str(sede2["id"]),
            "codigo": area1["codigo"],
            "nombre": area1["nombre"],
            "activa": True,
        },
        headers=headers,
    )
    # Debe dar 409 porque area tiene ubicacion activa que tiene empleado activo
    assert resp.status_code == 409
    assert "conflicto" in resp.json()["code"]


@pytest.mark.asyncio
async def test_mover_area_con_ubicacion_activa_es_409(cliente, admin):
    """Cambio de padre con ubicaciones activas -> 409 (no se puede mover
    area con ubicaciones activas)."""
    admin_access = admin["access"]

    # Crear jerarquia: sede -> area -> ubicacion (sin empleados, pero ubicacion activa)
    sede1 = await _crear_sede_http(cliente, admin_access, "SED-MV1", "Sede Move 1", "Dir 1")
    area1 = await _crear_area_http(cliente, admin_access, sede1["id"], "AREA-MV1", "Area Move 1")
    _ = await _crear_ubicacion_http(
        cliente, admin_access, area1["id"], "UBI-MV1", "Ubicacion Activa"
    )

    # Crear segunda sede
    sede2 = await _crear_sede_http(cliente, admin_access, "SED-MV2", "Sede Move 2", "Dir 2")

    # Intentar mover area1 a sede2 (tiene ubicacion activa -> 409)
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/areas/{area1['id']}",
        json={
            "sede_id": str(sede2["id"]),
            "codigo": area1["codigo"],
            "nombre": area1["nombre"],
            "activa": True,
        },
        headers=headers,
    )
    # Debe dar 409 porque area tiene ubicacion activa
    assert resp.status_code == 409
    assert "conflicto" in resp.json()["code"]


@pytest.mark.asyncio
async def test_mover_area_sin_ubicaciones_activas_permitido(cliente, admin):
    """Cambio de padre SIN ubicaciones activas -> 200
    (se permite mover area sin ubicaciones activas)."""
    admin_access = admin["access"]

    # Crear area SIN ubicaciones
    sede1 = await _crear_sede_http(cliente, admin_access, "SED-MV1", "Sede Move 1", "Dir 1")
    area1 = await _crear_area_http(cliente, admin_access, sede1["id"], "AREA-MV1", "Area Move 1")
    # NO crear ubicaciones

    # Crear segunda sede
    sede2 = await _crear_sede_http(cliente, admin_access, "SED-MV2", "Sede Move 2", "Dir 2")

    # Mover area1 a sede2 (no tiene ubicaciones -> permitido)
    headers = autorizacion(admin_access)
    resp = await cliente.put(
        f"/api/v1/areas/{area1['id']}",
        json={
            "sede_id": str(sede2["id"]),
            "codigo": area1["codigo"],
            "nombre": area1["nombre"],
            "activa": True,
        },
        headers=headers,
    )
    # Debe dar 200 porque area no tiene ubicaciones activas
    assert resp.status_code == 200
    assert resp.json()["sede_id"] == str(sede2["id"])


# ===================== Password con espacios =====================


@pytest.mark.asyncio
async def test_password_con_espacios_preservados(cliente, admin):
    """POST usuario con password con espacios iniciales/finales ->
    login exitoso preservando espacios."""
    admin_access = admin["access"]
    headers = autorizacion(admin_access)

    # Password con espacios al inicio y final (no debe ser trimmado)
    password_con_espacios = "  MiPass123  "
    resp = await cliente.post(
        "/api/v1/usuarios",
        json={
            "correo": "espacios@inventario.local",
            "nombre_completo": "Test Espacios",
            "password": password_con_espacios,
            "roles": ["tecnico"],
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    # Login con el password exacto (incluyendo espacios)
    login = await cliente.post(
        "/api/v1/auth/login",
        json={"email": "espacios@inventario.local", "password": password_con_espacios},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login.status_code == 200
    assert "access_token" in login.json()

    # Login con password sin espacios debe FALLAR
    login_fallo = await cliente.post(
        "/api/v1/auth/login",
        json={"email": "espacios@inventario.local", "password": "MiPass123"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login_fallo.status_code == 401
