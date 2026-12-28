import { Fragment, useCallback, useEffect, useState } from 'react';

const API_BASE = '/api';

async function requestJson(path, { method = 'GET', body } = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';

  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });

  if (!response.ok) {
    const errorBody = await response.json().catch(() => null);
    const detail = errorBody?.detail;
    const message = Array.isArray(detail)
      ? detail.map((issue) => issue.msg).join('; ')
      : typeof detail === 'string'
        ? detail
        : `HTTP ${response.status}`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }

  return response.json();
}

function makeEndpointPatch(editingEndpoint) {
  if (!editingEndpoint) return {};

  const { initial, form } = editingEndpoint;
  const values = {
    id_residente: form.id_residente.trim() || null,
    id_equipo: form.id_equipo || null,
    transport: form.transport,
    context: form.context.trim(),
    max_contacts: Number(form.max_contacts),
  };

  return Object.fromEntries(
    Object.entries(values).filter(
      ([field, value]) => value !== initial[field],
    ),
  );
}

function registrationLabel(value) {
  return {
    registered: 'Registrado',
    unregistered: 'Sin registrar',
    not_found: 'No encontrado',
  }[value] ?? value ?? '—';
}

function reachabilityLabel(value) {
  return {
    reachable: 'Alcanzable',
    unreachable: 'No alcanzable',
    no_contact: 'Sin contacto',
    unknown: 'Desconocido',
  }[value] ?? value ?? '—';
}

function deviceStateLabel(value) {
  return {
    Unavailable: 'No disponible',
    'Not in use': 'Disponible',
    'In use': 'En uso',
    Busy: 'Ocupado',
    Ringing: 'Timbrando',
    'On Hold': 'En espera',
  }[value] ?? value ?? '—';
}

function formatCallDateTime(value) {
  if (!value) return '—';

  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('es-EC');
}

function endpointComplexPrefix(endpointId) {
  return /^([A-Za-z0-9_.-]+)K[0-9]{4}$/.exec(endpointId)?.[1] ?? null;
}

function makeDialplanPatch(editor) {
  if (!editor) return {};

  const values = {
    context: editor.form.context.trim(),
    exten: editor.form.exten.trim(),
    priority: Number(editor.form.priority),
    app: editor.form.app,
    appdata: editor.form.appdata === '' ? null : editor.form.appdata,
  };

  if (editor.mode === 'create') {
    return { ...values, appdata: editor.form.appdata };
  }

  return Object.fromEntries(
    Object.entries(values).filter(
      ([field, value]) => value !== editor.initial[field],
    ),
  );
}

function Status({ ok, label }) {
  return (
    <span className={`status ${ok ? 'status-ok' : 'status-error'}`}>
      <span className="status-dot" />
      {label}
    </span>
  );
}

function getEndpointCallState(endpoint, calls) {
  const endpointIds = [
    endpoint.endpoint_id,
    endpoint.administrative?.id_cliente,
    endpoint.administrative?.extension,
    endpoint.contacts?.[0]?.Endpoint,
  ].filter(Boolean);

  const isEndpointChannel = (value) => {
    const channel = String(value ?? '').trim();
    return endpointIds.some((id) =>
      channel === id ||
      channel === `PJSIP/${id}` ||
      channel.startsWith(`PJSIP/${id}-`),
    );
  };

  const relatedCalls = calls.filter((call) =>
    [
      call.caller,
      call.destination,
      ...(Array.isArray(call.channels) ? call.channels : []),
    ].some(isEndpointChannel),
  );

  if (relatedCalls.some((call) => call.status === 'answered')) {
    return 'En llamada';
  }
  if (relatedCalls.length > 0) return 'Timbrando';
  if (Number(endpoint.asterisk?.active_channels) > 0) return 'En llamada';

  return (
    endpoint.asterisk?.registration_status === 'registered' &&
    endpoint.asterisk?.reachability_status === 'reachable'
  )
    ? 'Activo'
    : 'Inactivo';
}

function CallState({ label }) {
  const stateClass = {
    Activo: 'call-state-active',
    Inactivo: 'call-state-inactive',
    Timbrando: 'call-state-ringing',
    'En llamada': 'call-state-in-call',
  }[label] ?? 'call-state-inactive';

  return <span className={`call-state ${stateClass}`}>{label}</span>;
}

function Metric({ title, value, detail }) {
  return (
    <article className="metric-card">
      <p className="metric-title">{title}</p>
      <strong className="metric-value">{value}</strong>
      <p className="metric-detail">{detail}</p>
    </article>
  );
}

function AdminDashboard() {
  const [health, setHealth] = useState(null);
  const [monitor, setMonitor] = useState(null);
  const [activeCallSnapshot, setActiveCallSnapshot] = useState({
    ami_connected: false,
    calls: [],
  });
  const [ariSnapshot, setAriSnapshot] = useState({
    configured: false,
    connected: false,
    channels: [],
    bridges: [],
    endpoints: [],
    deviceStates: [],
    error: '',
  });
  const [callHistory, setCallHistory] = useState([]);
  const [callHistoryError, setCallHistoryError] = useState('');
  const [complexes, setComplexes] = useState([]);
  const [equipment, setEquipment] = useState([]);
  const [residents, setResidents] = useState([]);
  const [dialplanRules, setDialplanRules] = useState([]);
  const [errors, setErrors] = useState([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdate, setLastUpdate] = useState(null);
  const [editingEndpoint, setEditingEndpoint] = useState(null);
  const [savingEndpoint, setSavingEndpoint] = useState(false);
  const [editError, setEditError] = useState('');
  const [editNotice, setEditNotice] = useState('');
  const [createForm, setCreateForm] = useState(null);
  const [createdEndpoint, setCreatedEndpoint] = useState(null);
  const [createSaving, setCreateSaving] = useState(false);
  const [createError, setCreateError] = useState('');
  const [complexForm, setComplexForm] = useState(null);
  const [complexSaving, setComplexSaving] = useState(false);
  const [complexError, setComplexError] = useState('');
  const [equipmentForm, setEquipmentForm] = useState(null);
  const [equipmentSaving, setEquipmentSaving] = useState(false);
  const [equipmentError, setEquipmentError] = useState('');
  const [residentForm, setResidentForm] = useState(null);
  const [residentSaving, setResidentSaving] = useState(false);
  const [residentError, setResidentError] = useState('');
  const [endpointActionId, setEndpointActionId] = useState(null);
  const [endpointActionError, setEndpointActionError] = useState('');
  const [endpointActionNotice, setEndpointActionNotice] = useState('');
  const [expandedEndpointId, setExpandedEndpointId] = useState(null);
  const [ruleEditor, setRuleEditor] = useState(null);
  const [ruleSaving, setRuleSaving] = useState(false);
  const [ruleError, setRuleError] = useState('');
  const [ruleActionId, setRuleActionId] = useState(null);
  const [callError, setCallError] = useState('');
  const [callNotice, setCallNotice] = useState('');
  const [callActionChannel, setCallActionChannel] = useState(null);
  const [originateForm, setOriginateForm] = useState(null);
  const [originateSaving, setOriginateSaving] = useState(false);
  const [originateError, setOriginateError] = useState('');
  const [eventStreamConnected, setEventStreamConnected] = useState(false);
  const [activeSection, setActiveSection] = useState(
    () => window.location.hash || '#dashboard',
  );

  const amiConnected = monitor?.ami_connected === true;

  const refreshActiveCalls = useCallback(async () => {
    if (!amiConnected) {
      setActiveCallSnapshot({ ami_connected: false, calls: [] });
      setCallError('');
      return;
    }

    try {
      const result = await requestJson('/endpoints/calls/active');
      setActiveCallSnapshot({
        ami_connected: result.ami_connected === true,
        calls: Array.isArray(result.calls) ? result.calls : [],
      });
      setCallError('');
    } catch (error) {
      setActiveCallSnapshot({ ami_connected: false, calls: [] });
      setCallError(`Llamadas activas: ${error.message}`);
    }
  }, [amiConnected]);

  const refreshCallHistory = useCallback(async () => {
    try {
      const result = await requestJson('/endpoints/calls/history');
      setCallHistory(Array.isArray(result.calls) ? result.calls : []);
      setCallHistoryError('');
    } catch (error) {
      setCallHistoryError(error.message);
    }
  }, []);

  const refreshARI = useCallback(async () => {
    let status;
    try {
      status = await requestJson('/ari/status');
    } catch (error) {
      setAriSnapshot((current) => ({
        ...current,
        configured: false,
        connected: false,
        error: error.message,
      }));
      return;
    }

    if (!status.connected) {
      setAriSnapshot({
        configured: status.configured === true,
        connected: false,
        channels: [],
        bridges: [],
        endpoints: [],
        deviceStates: [],
        error: '',
      });
      return;
    }

    const results = await Promise.allSettled([
      requestJson('/ari/channels'),
      requestJson('/ari/bridges'),
      requestJson('/ari/endpoints'),
      requestJson('/ari/device-states'),
    ]);
    const errors = [];
    const readList = (result, label) => {
      if (result.status === 'rejected') {
        errors.push(`${label}: ${result.reason.message}`);
        return [];
      }
      return Array.isArray(result.value) ? result.value : [];
    };

    setAriSnapshot({
      configured: true,
      connected: true,
      channels: readList(results[0], 'Canales ARI'),
      bridges: readList(results[1], 'Bridges ARI'),
      endpoints: readList(results[2], 'Endpoints ARI'),
      deviceStates: readList(results[3], 'Estados de dispositivos ARI'),
      error: errors.join(' · '),
    });
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    const nextErrors = [];

    try {
      const result = await requestJson('/health');
      setHealth(result);
    } catch (error) {
      setHealth(null);
      nextErrors.push(`API / base de datos: ${error.message}`);
    }

    try {
      const result = await requestJson('/endpoints/monitor');
      setMonitor(result);
    } catch (error) {
      setMonitor(null);
      nextErrors.push(`Monitor de Asterisk: ${error.message}`);
    }

    try {
      const result = await requestJson('/complex/list');
      setComplexes(Array.isArray(result) ? result : []);
    } catch (error) {
      setComplexes([]);
      nextErrors.push(`Conjuntos: ${error.message}`);
    }

    try {
      const result = await requestJson('/endpoints/equipos');
      setEquipment(Array.isArray(result) ? result : []);
    } catch (error) {
      setEquipment([]);
      nextErrors.push(`Equipos: ${error.message}`);
    }

    try {
      const result = await requestJson('/endpoints/residentes');
      setResidents(Array.isArray(result) ? result : []);
    } catch (error) {
      setResidents([]);
      nextErrors.push(`Residentes: ${error.message}`);
    }

    try {
      const result = await requestJson('/dialplan/rules');
      setDialplanRules(Array.isArray(result) ? result : []);
    } catch (error) {
      setDialplanRules([]);
      nextErrors.push(`Dialplan: ${error.message}`);
    }

    setErrors(nextErrors);
    setLastUpdate(new Date());
    setLoading(false);
  }, []);

  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, 15000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    refreshActiveCalls();
    const interval = activeCallSnapshot.calls.length > 0 ? 1000 : 5000;
    const timer = window.setInterval(refreshActiveCalls, interval);
    return () => window.clearInterval(timer);
  }, [activeCallSnapshot.calls.length, refreshActiveCalls]);

  useEffect(() => {
    refreshCallHistory();
    const timer = window.setInterval(refreshCallHistory, 15000);
    return () => window.clearInterval(timer);
  }, [refreshCallHistory]);

  useEffect(() => {
    refreshARI();
    const timer = window.setInterval(refreshARI, 10000);
    return () => window.clearInterval(timer);
  }, [refreshARI]);

  useEffect(() => {
    const source = new EventSource('/api/endpoints/events');
    let monitorTimer;
    let callsTimer;
    let historyTimer;
    let ariTimer;

    source.onopen = () => setEventStreamConnected(true);
    source.onerror = () => setEventStreamConnected(false);
    source.addEventListener('registration', () => {
      window.clearTimeout(monitorTimer);
      monitorTimer = window.setTimeout(refresh, 400);
    });
    source.addEventListener('call', () => {
      window.clearTimeout(callsTimer);
      callsTimer = window.setTimeout(refreshActiveCalls, 250);
      window.clearTimeout(historyTimer);
      historyTimer = window.setTimeout(refreshCallHistory, 350);
    });
    const refreshARIOnEvent = () => {
      window.clearTimeout(ariTimer);
      ariTimer = window.setTimeout(refreshARI, 300);
    };
    source.addEventListener('ari_call', refreshARIOnEvent);
    source.addEventListener('ari_bridge', refreshARIOnEvent);
    source.addEventListener('ari_endpoint', refreshARIOnEvent);

    return () => {
      window.clearTimeout(monitorTimer);
      window.clearTimeout(callsTimer);
      window.clearTimeout(historyTimer);
      window.clearTimeout(ariTimer);
      source.close();
    };
  }, [refresh, refreshActiveCalls, refreshCallHistory, refreshARI]);

  useEffect(() => {
    function updateActiveSection() {
      setActiveSection(window.location.hash || '#dashboard');
    }

    window.addEventListener('hashchange', updateActiveSection);
    return () => window.removeEventListener('hashchange', updateActiveSection);
  }, []);

  const summary = monitor?.summary ?? {};
  const endpoints = Array.isArray(monitor?.endpoints) ? monitor.endpoints : [];
  const activeCallItems = activeCallSnapshot.calls;

  const registered = endpoints.filter(
    (endpoint) =>
      endpoint.asterisk?.registration_status === 'registered',
  ).length;

  const endpointOptions = endpoints
    .map((endpoint) => {
      const id = endpoint.administrative?.id_cliente;
      if (
        !id ||
        !endpointComplexPrefix(id) ||
        endpoint.asterisk?.found !== true
      ) return null;
      return {
        id,
        extension: endpoint.administrative?.extension ?? id,
        tipo: endpoint.administrative?.tipo,
        registered: endpoint.asterisk?.registration_status === 'registered',
      };
    })
    .filter((endpoint) => endpoint && endpoint.tipo !== 'trunk');

  const originOptions = endpointOptions.filter((endpoint) => endpoint.registered);
  const hasRoutableDestination = originOptions.some((origin) =>
    endpointOptions.some(
      (endpoint) =>
        endpoint.id !== origin.id &&
        endpointComplexPrefix(endpoint.id) ===
          endpointComplexPrefix(origin.id),
    ),
  );

  function startEditing(endpoint) {
    const administrative = endpoint.administrative;
    const sip = endpoint.sip_configuration;
    const initial = {
      id_residente: administrative.id_residente ?? null,
      id_equipo: administrative.id_equipo ?? '',
      transport: sip.transport ?? 'udp',
      context: sip.context ?? 'internal',
      max_contacts: sip.max_contacts ?? 1,
    };

    setEditingEndpoint({
      id_cliente: administrative.id_cliente,
      initial,
      form: {
        ...initial,
        id_residente: initial.id_residente ?? '',
        id_equipo: initial.id_equipo ?? '',
        max_contacts: String(initial.max_contacts),
        id_conjunto: administrative.id_conjunto,
      },
    });
    setEditError('');
    setEditNotice('');
  }

  function updateEditingField(event) {
    const { name, value } = event.target;
    setEditingEndpoint((current) => ({
      ...current,
      form: { ...current.form, [name]: value },
    }));
  }

  async function saveEndpoint(event) {
    event.preventDefault();
    const patch = makeEndpointPatch(editingEndpoint);
    if (Object.keys(patch).length === 0) return;

    setSavingEndpoint(true);
    setEditError('');
    setEditNotice('');

    try {
      await requestJson(
        `/endpoints/${encodeURIComponent(editingEndpoint.id_cliente)}`,
        { method: 'PATCH', body: patch },
      );
      setEditingEndpoint(null);
      setEditNotice('Extensión actualizada correctamente.');
      await refresh();
    } catch (error) {
      setEditError(error.message);
    } finally {
      setSavingEndpoint(false);
    }
  }

  function openCreateEndpoint() {
    const defaultComplex =
      complexes.find((complex) => complex.id_hex !== '0000') ?? complexes[0];
    const defaultEquipment = equipment.find(
      (item) =>
        item.id_conjunto === defaultComplex?.id_conjunto && !item.asignado,
    );
    setCreatedEndpoint(null);
    setCreateError('');
    setCreateForm({
      id_conjunto: defaultComplex?.id_conjunto ?? '',
      id_equipo: defaultEquipment?.id_equipo ?? '',
      id_residente: '',
      transport: 'udp',
      context: 'internal',
      max_contacts: '1',
    });
  }

  function updateCreateField(event) {
    const { name, value } = event.target;
    setCreateForm((current) => {
      if (name === 'id_conjunto') {
        const availableEquipment = equipment.find(
          (item) => item.id_conjunto === value && !item.asignado,
        );
        return {
          ...current,
          id_conjunto: value,
          id_equipo: availableEquipment?.id_equipo ?? '',
          id_residente: '',
        };
      }
      return { ...current, [name]: value };
    });
  }

  function openCreateComplex() {
    setComplexError('');
    setComplexForm({ id_conjunto: '', nombre: '' });
  }

  async function createComplex(event) {
    event.preventDefault();
    setComplexSaving(true);
    setComplexError('');
    try {
      await requestJson('/complex/create', {
        method: 'POST',
        body: {
          id_conjunto: complexForm.id_conjunto.trim(),
          nombre: complexForm.nombre.trim(),
        },
      });
      setComplexForm(null);
      await refresh();
    } catch (error) {
      setComplexError(error.message);
    } finally {
      setComplexSaving(false);
    }
  }

  async function deleteComplex(complex) {
    if (complex.id_hex === '0000') return;
    if (!window.confirm(`¿Eliminar el conjunto ${complex.nombre}?`)) return;
    setComplexError('');
    try {
      await requestJson(`/complex/${encodeURIComponent(complex.id_conjunto)}`, {
        method: 'DELETE',
      });
      await refresh();
    } catch (error) {
      setComplexError(error.message);
    }
  }

  function openCreateEquipment(idConjunto) {
    setEquipmentError('');
    setEquipmentForm({
      mode: 'create',
      id_equipo: '',
      id_conjunto: idConjunto,
      form: { nombre: '', detalle: '' },
    });
  }

  function openEditEquipment(item) {
    setEquipmentError('');
    setEquipmentForm({
      mode: 'edit',
      id_equipo: item.id_equipo,
      id_conjunto: item.id_conjunto,
      initial: { nombre: item.nombre, detalle: item.detalle ?? null },
      form: { nombre: item.nombre, detalle: item.detalle ?? '' },
    });
  }

  function updateEquipmentField(event) {
    const { name, value } = event.target;
    setEquipmentForm((current) => ({
      ...current,
      form: { ...current.form, [name]: value },
    }));
  }

  async function saveEquipment(event) {
    event.preventDefault();
    const isCreating = equipmentForm.mode === 'create';
    const body = isCreating
      ? {
          id_equipo: equipmentForm.id_equipo.trim(),
          id_conjunto: equipmentForm.id_conjunto,
          nombre: equipmentForm.form.nombre.trim(),
          detalle: equipmentForm.form.detalle.trim() || null,
        }
      : Object.fromEntries(
          Object.entries({
            nombre: equipmentForm.form.nombre.trim(),
            detalle: equipmentForm.form.detalle.trim() || null,
          }).filter(([field, value]) => value !== equipmentForm.initial[field]),
        );

    if (!isCreating && Object.keys(body).length === 0) return;
    setEquipmentSaving(true);
    setEquipmentError('');
    try {
      await requestJson(
        isCreating
          ? '/endpoints/equipos'
          : `/endpoints/equipos/${encodeURIComponent(equipmentForm.id_equipo)}?id_conjunto=${encodeURIComponent(equipmentForm.id_conjunto)}`,
        { method: isCreating ? 'POST' : 'PATCH', body },
      );
      setEquipmentForm(null);
      await refresh();
    } catch (error) {
      setEquipmentError(error.message);
    } finally {
      setEquipmentSaving(false);
    }
  }

  async function deleteEquipment(item) {
    if (
      !window.confirm(
        `¿Eliminar el equipo ${item.nombre} (${item.id_equipo})?`,
      )
    ) {
      return;
    }
    setEquipmentError('');
    try {
      await requestJson(
        `/endpoints/equipos/${encodeURIComponent(item.id_equipo)}?id_conjunto=${encodeURIComponent(item.id_conjunto)}`,
        { method: 'DELETE' },
      );
      await refresh();
    } catch (error) {
      setEquipmentError(error.message);
    }
  }

  function openCreateResident() {
    const defaultComplex =
      complexes.find((complex) => complex.id_hex !== '0000') ?? complexes[0];
    setResidentError('');
    setResidentForm({
      mode: 'create',
      initial: {},
      form: {
        id_conjunto: defaultComplex?.id_conjunto ?? '',
        id_residente: '',
        nombres: '',
        apellidos: '',
        id_unidad_habitacional: '',
      },
    });
  }

  function openEditResident(resident) {
    setResidentError('');
    const initial = {
      nombres: resident.nombres,
      apellidos: resident.apellidos,
      id_unidad_habitacional: resident.id_unidad_habitacional ?? null,
    };
    setResidentForm({
      mode: 'edit',
      id_residente: resident.id_residente,
      id_conjunto: resident.id_conjunto,
      initial,
      form: {
        ...initial,
        id_unidad_habitacional: initial.id_unidad_habitacional ?? '',
      },
    });
  }

  function updateResidentField(event) {
    const { name, value } = event.target;
    setResidentForm((current) => ({
      ...current,
      form: { ...current.form, [name]: value },
    }));
  }

  async function saveResident(event) {
    event.preventDefault();
    const isCreating = residentForm.mode === 'create';
    const values = {
      nombres: residentForm.form.nombres.trim(),
      apellidos: residentForm.form.apellidos.trim(),
      id_unidad_habitacional:
        residentForm.form.id_unidad_habitacional.trim() || null,
    };
    const body = isCreating
      ? {
          ...values,
          id_conjunto: residentForm.form.id_conjunto,
          id_residente: residentForm.form.id_residente.trim(),
        }
      : Object.fromEntries(
          Object.entries(values).filter(
            ([field, value]) => value !== residentForm.initial[field],
          ),
        );
    if (!isCreating && Object.keys(body).length === 0) return;

    setResidentSaving(true);
    setResidentError('');
    try {
      await requestJson(
        isCreating
          ? '/endpoints/residentes'
          : `/endpoints/residentes/${encodeURIComponent(residentForm.id_residente)}?id_conjunto=${encodeURIComponent(residentForm.id_conjunto)}`,
        { method: isCreating ? 'POST' : 'PATCH', body },
      );
      setResidentForm(null);
      await refresh();
    } catch (error) {
      setResidentError(error.message);
    } finally {
      setResidentSaving(false);
    }
  }

  async function deleteResident(resident) {
    if (
      !window.confirm(
        `¿Eliminar al residente ${resident.nombres} ${resident.apellidos}?`,
      )
    ) {
      return;
    }
    setResidentError('');
    try {
      await requestJson(
        `/endpoints/residentes/${encodeURIComponent(resident.id_residente)}?id_conjunto=${encodeURIComponent(resident.id_conjunto)}`,
        { method: 'DELETE' },
      );
      await refresh();
    } catch (error) {
      setResidentError(error.message);
    }
  }

  async function createEndpoint(event) {
    event.preventDefault();
    setCreateSaving(true);
    setCreateError('');

    const payload = {
      id_conjunto: createForm.id_conjunto,
      id_equipo: createForm.id_equipo || null,
      id_residente: createForm.id_residente,
      transport: createForm.transport,
      context: createForm.context.trim(),
      max_contacts: Number(createForm.max_contacts),
    };

    try {
      const result = await requestJson('/endpoints/create/endpoint', {
        method: 'POST',
        body: payload,
      });
      setCreateForm(null);
      setCreatedEndpoint(result);
      await refresh();
    } catch (error) {
      setCreateError(error.message);
    } finally {
      setCreateSaving(false);
    }
  }

  async function updateEndpointStatus(endpoint) {
    const idCliente = endpoint.administrative.id_cliente;
    const nextEnabled = !endpoint.administrative.enabled;
    setEndpointActionId(idCliente);
    setEndpointActionError('');
    setEndpointActionNotice('');

    try {
      await requestJson(
        `/endpoints/${encodeURIComponent(idCliente)}/status`,
        { method: 'PATCH', body: { estado: nextEnabled } },
      );
      setEndpointActionNotice(
        `${endpoint.administrative.extension}: ${
          nextEnabled ? 'habilitada' : 'deshabilitada'
        }.`,
      );
      await refresh();
    } catch (error) {
      setEndpointActionError(error.message);
    } finally {
      setEndpointActionId(null);
    }
  }

  async function deleteEndpoint(endpoint) {
    const { id_cliente: idCliente, extension } = endpoint.administrative;
    if (
      !window.confirm(
        `¿Eliminar la extensión ${extension} (${idCliente})? Esta acción no se puede deshacer.`,
      )
    ) {
      return;
    }

    setEndpointActionId(idCliente);
    setEndpointActionError('');
    setEndpointActionNotice('');

    try {
      await requestJson(`/endpoints/${encodeURIComponent(idCliente)}`, {
        method: 'DELETE',
      });
      setEndpointActionNotice(`Extensión ${extension} eliminada.`);
      await refresh();
    } catch (error) {
      setEndpointActionError(error.message);
    } finally {
      setEndpointActionId(null);
    }
  }

  function openCreateRule() {
    setRuleError('');
    setRuleEditor({
      mode: 'create',
      id: null,
      initial: {},
      form: {
        context: 'internal',
        exten: '',
        priority: '1',
        app: 'NoOp',
        appdata: '',
      },
    });
  }

  function openEditRule(rule) {
    const initial = {
      context: rule.context,
      exten: rule.exten,
      priority: rule.priority,
      app: rule.app,
      appdata: rule.appdata ?? null,
    };
    setRuleError('');
    setRuleEditor({
      mode: 'edit',
      id: rule.id,
      initial,
      form: { ...initial, priority: String(initial.priority), appdata: initial.appdata ?? '' },
    });
  }

  function updateRuleField(event) {
    const { name, value } = event.target;
    setRuleEditor((current) => ({
      ...current,
      form: { ...current.form, [name]: value },
    }));
  }

  async function saveRule(event) {
    event.preventDefault();
    const payload = makeDialplanPatch(ruleEditor);
    if (Object.keys(payload).length === 0) return;

    setRuleSaving(true);
    setRuleError('');
    const isCreating = ruleEditor.mode === 'create';

    try {
      await requestJson(
        isCreating ? '/dialplan/rules' : `/dialplan/rules/${ruleEditor.id}`,
        {
          method: isCreating ? 'POST' : 'PATCH',
          body: payload,
        },
      );
      setRuleEditor(null);
      await refresh();
    } catch (error) {
      setRuleError(error.message);
    } finally {
      setRuleSaving(false);
    }
  }

  async function deleteRule(rule) {
    if (
      !window.confirm(
        `¿Eliminar ${rule.context}, ${rule.exten}, prioridad ${rule.priority}?`,
      )
    ) {
      return;
    }

    setRuleActionId(rule.id);
    setRuleError('');
    try {
      await requestJson(`/dialplan/rules/${rule.id}`, { method: 'DELETE' });
      await refresh();
    } catch (error) {
      setRuleError(error.message);
    } finally {
      setRuleActionId(null);
    }
  }

  function openOriginateForm() {
    const origin = originOptions[0];
    const originPrefix = endpointComplexPrefix(origin?.id ?? '');
    const destination = endpointOptions.find(
      (endpoint) =>
        endpoint.id !== origin?.id &&
        endpointComplexPrefix(endpoint.id) === originPrefix,
    );
    setOriginateError('');
    setCallNotice('');
    setOriginateForm({
      origen: origin?.id ?? '',
      destino: destination?.id ?? '',
      timeout: '30',
    });
  }

  function updateOriginateField(event) {
    const { name, value } = event.target;
    setOriginateForm((current) => {
      const next = { ...current, [name]: value };
      if (
        name === 'origen' &&
        (next.destino === value ||
          endpointComplexPrefix(next.destino) !==
            endpointComplexPrefix(value))
      ) {
        next.destino =
          endpointOptions.find(
            (endpoint) =>
              endpoint.id !== value &&
              endpointComplexPrefix(endpoint.id) ===
                endpointComplexPrefix(value),
          )?.id ?? '';
      }
      return next;
    });
  }

  async function originateCall(event) {
    event.preventDefault();
    setOriginateSaving(true);
    setOriginateError('');
    setCallNotice('');

    try {
      const result = await requestJson('/endpoints/originate', {
        method: 'POST',
        body: {
          ...originateForm,
          timeout: Number(originateForm.timeout),
        },
      });
      setCallNotice(
        `Solicitud aceptada para llamar de ${result.origen} a ${result.destino}. Aún no confirma que contestaron.`,
      );
      setOriginateForm(null);
      await refreshActiveCalls();
    } catch (error) {
      setOriginateError(error.message);
    } finally {
      setOriginateSaving(false);
    }
  }

  async function hangupChannel(channel) {
    if (!window.confirm(`¿Colgar el canal ${channel}?`)) return;

    setCallActionChannel(channel);
    setCallError('');
    setCallNotice('');
    try {
      const result = await requestJson('/endpoints/hangup', {
        method: 'POST',
        body: { channel },
      });
      setCallNotice(result.message);
      await refreshActiveCalls();
    } catch (error) {
      setCallError(`No se pudo colgar ${channel}: ${error.message}`);
    } finally {
      setCallActionChannel(null);
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">A</div>
          <div>
            <strong>ASTERISK 24</strong>
            <span>Administration Panel</span>
          </div>
        </div>

        <p className="nav-caption">PLATAFORMA</p>
        <nav>
          <a
            className={`nav-item ${activeSection === '#dashboard' ? 'active' : ''}`}
            href="#dashboard"
            aria-current={activeSection === '#dashboard' ? 'page' : undefined}
          >
            Dashboard
          </a>
          <a
            className={`nav-item ${activeSection === '#extensiones' ? 'active' : ''}`}
            href="#extensiones"
            aria-current={activeSection === '#extensiones' ? 'page' : undefined}
          >
            Extensiones
          </a>
          <a
            className={`nav-item ${activeSection === '#monitoreo' ? 'active' : ''}`}
            href="#monitoreo"
            aria-current={activeSection === '#monitoreo' ? 'page' : undefined}
          >
            Monitoreo
          </a>
          <a
            className={`nav-item ${activeSection === '#ari' ? 'active' : ''}`}
            href="#ari"
            aria-current={activeSection === '#ari' ? 'page' : undefined}
          >
            ARI
          </a>
          <a
            className={`nav-item ${activeSection === '#llamadas' ? 'active' : ''}`}
            href="#llamadas"
            aria-current={activeSection === '#llamadas' ? 'page' : undefined}
          >
            Llamadas
          </a>
          <a
            className={`nav-item ${activeSection === '#dialplan' ? 'active' : ''}`}
            href="#dialplan"
            aria-current={activeSection === '#dialplan' ? 'page' : undefined}
          >
            Dialplan
          </a>
          <a
            className={`nav-item ${activeSection === '#historial' ? 'active' : ''}`}
            href="#historial"
            aria-current={activeSection === '#historial' ? 'page' : undefined}
          >
            Historial
          </a>
          <a
            className={`nav-item ${activeSection === '#conjuntos' ? 'active' : ''}`}
            href="#conjuntos"
            aria-current={activeSection === '#conjuntos' ? 'page' : undefined}
          >
            Conjuntos y equipos
          </a>
          <a
            className={`nav-item ${activeSection === '#residentes' ? 'active' : ''}`}
            href="#residentes"
            aria-current={activeSection === '#residentes' ? 'page' : undefined}
          >
            Residentes
          </a>
          <a
            className={`nav-item ${activeSection === '#usuarios' ? 'active' : ''}`}
            href="#usuarios"
            aria-current={activeSection === '#usuarios' ? 'page' : undefined}
          >
            Usuarios y perfiles
          </a>
        </nav>

        <div className="sidebar-footer">
          <span className="server-indicator" />
          Central telefónica
          <small>Asterisk 24</small>
        </div>
      </aside>

      <main className="main-content" id="dashboard">
        <header className="topbar">
          <div>
            <p className="eyebrow">CENTRAL TELEFÓNICA</p>
            <h1>Dashboard</h1>
          </div>
          <div className="topbar-actions">
            <button className="refresh-button" onClick={refresh} disabled={loading}>
              {loading ? 'Consultando...' : 'Actualizar datos'}
            </button>
          </div>
        </header>

        <section className="welcome">
          <div>
            <p className="eyebrow">ASTERISK PROJECT</p>
            <h2>Panel de administración</h2>
            <p>Supervisión de la central y sus recursos en tiempo real.</p>
          </div>
          <div className="version-tag">VERSIÓN 24</div>
        </section>

        <section className="section" id="monitoreo">
          <div className="section-heading">
            <div>
              <h2>Estado de los servicios</h2>
              <p>Conectividad con el backend y Asterisk.</p>
            </div>
          </div>

          <div className="service-grid">
            <article className="service-card">
              <div>
                <span className="service-label">API FASTAPI</span>
                <strong>{health?.status === 'ok' ? 'Disponible' : 'Sin conexión'}</strong>
              </div>
              <Status ok={health?.status === 'ok'} label={health?.status === 'ok' ? 'Online' : 'Offline'} />
            </article>

            <article className="service-card">
              <div>
                <span className="service-label">POSTGRESQL</span>
                <strong>{health?.database === 'connected' ? 'Conectado' : 'No disponible'}</strong>
              </div>
              <Status ok={health?.database === 'connected'} label={health?.database === 'connected' ? 'Online' : 'Offline'} />
            </article>

            <article className="service-card">
              <div>
                <span className="service-label">ASTERISK AMI</span>
                <strong>{amiConnected ? 'Conectado' : 'Sin conexión'}</strong>
                <small className="service-detail">
                  Eventos UI: {eventStreamConnected ? 'en tiempo real' : 'reconectando'}
                </small>
              </div>
              <Status ok={amiConnected} label={amiConnected ? 'Online' : 'Offline'} />
            </article>

            <article className="service-card">
              <div>
                <span className="service-label">ASTERISK ARI</span>
                <strong>
                  {ariSnapshot.connected
                    ? 'Conectado'
                    : ariSnapshot.configured
                      ? 'Sin conexión'
                      : 'No configurado'}
                </strong>
                <small className="service-detail">
                  Eventos UI: {eventStreamConnected ? 'en tiempo real' : 'reconectando'}
                </small>
              </div>
              <Status
                ok={ariSnapshot.connected}
                label={ariSnapshot.connected ? 'Online' : 'Offline'}
              />
            </article>
          </div>
        </section>

        <section className="section" id="ari">
          <div className="section-heading">
            <div>
              <h2>Monitoreo ARI</h2>
              <p>
                Canales y bridges bajo ARI; no se combinan con los canales
                observados por AMI. El control de llamadas requiere que el canal
                entre en Stasis.
              </p>
            </div>
            <button
              className="action-button"
              type="button"
              onClick={refreshARI}
            >
              Actualizar ARI
            </button>
          </div>
          {ariSnapshot.error && (
            <p className="form-error" role="alert">
              {ariSnapshot.error}
            </p>
          )}
          <div className="metrics-grid">
            <Metric
              title="Canales ARI"
              value={ariSnapshot.channels.length}
              detail="Canales disponibles por REST"
            />
            <Metric
              title="Bridges ARI"
              value={ariSnapshot.bridges.length}
              detail="Con participantes"
            />
            <Metric
              title="Endpoints ARI"
              value={ariSnapshot.endpoints.length}
              detail="Endpoints SIP"
            />
            <Metric
              title="Estados de dispositivo"
              value={ariSnapshot.deviceStates.length}
              detail={
                ariSnapshot.deviceStates.length > 0
                  ? 'Estados publicados por Asterisk'
                  : 'No hay estados de dispositivo publicados por Asterisk'
              }
            />
          </div>

          <h3>Canales ARI activos</h3>
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Canal</th>
                  <th>Estado</th>
                  <th>Origen</th>
                  <th>Aplicación / Stasis</th>
                </tr>
              </thead>
              <tbody>
                {ariSnapshot.channels.map((channel) => (
                  <tr key={channel.id}>
                    <td>{channel.name ?? channel.id}</td>
                    <td>{channel.state ?? '—'}</td>
                    <td>{channel.caller?.number ?? '—'}</td>
                    <td>
                      {channel.dialplan?.app_name === 'Stasis'
                        ? `Stasis${channel.dialplan.app_data ? ` · ${channel.dialplan.app_data}` : ''}`
                        : channel.dialplan?.app_name ?? '—'}
                    </td>
                  </tr>
                ))}
                {ariSnapshot.channels.length === 0 && (
                  <tr>
                    <td colSpan="4" className="empty-state">
                      {ariSnapshot.connected
                        ? 'No hay canales controlados por ARI.'
                        : 'ARI no está conectado.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <h3>Bridges ARI y participantes</h3>
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Bridge</th>
                  <th>Tipo</th>
                  <th>Participantes</th>
                </tr>
              </thead>
              <tbody>
                {ariSnapshot.bridges.map((bridge) => (
                  <tr key={bridge.id}>
                    <td>{bridge.id}</td>
                    <td>{bridge.bridge_type ?? bridge.technology ?? '—'}</td>
                    <td>
                      {(bridge.channels ?? [])
                        .map((channelId) => {
                          const channel = ariSnapshot.channels.find(
                            (item) => item.id === channelId,
                          );
                          return channel?.name ?? channelId;
                        })
                        .join(', ') || 'Sin participantes'}
                    </td>
                  </tr>
                ))}
                {ariSnapshot.bridges.length === 0 && (
                  <tr>
                    <td colSpan="3" className="empty-state">
                      No hay bridges ARI activos.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <h3>Endpoints y estados de dispositivos ARI</h3>
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Recurso</th>
                  <th>Tecnología</th>
                  <th>Estado endpoint</th>
                </tr>
              </thead>
              <tbody>
                {ariSnapshot.endpoints.map((endpoint) => (
                  <tr key={`${endpoint.technology}:${endpoint.resource}`}>
                    <td>{endpoint.resource}</td>
                    <td>{endpoint.technology}</td>
                    <td>{endpoint.state ?? '—'}</td>
                  </tr>
                ))}
                {ariSnapshot.deviceStates.map((device) => (
                  <tr key={`device:${device.name}`}>
                    <td>{device.name}</td>
                    <td>Dispositivo</td>
                    <td>{device.state}</td>
                  </tr>
                ))}
                {ariSnapshot.endpoints.length === 0 &&
                  ariSnapshot.deviceStates.length === 0 && (
                    <tr>
                      <td colSpan="3" className="empty-state">
                        No hay endpoints ni estados de dispositivo disponibles.
                      </td>
                    </tr>
                  )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section">
          <div className="section-heading">
            <div>
              <h2>Resumen operativo</h2>
              <p>Información obtenida del monitor de endpoints.</p>
            </div>
          </div>

          <div className="metrics-grid">
            <Metric title="Extensiones" value={summary.total_endpoints ?? endpoints.length} detail="Configuradas / detectadas" />
            <Metric title="Registradas" value={summary.registered ?? registered} detail="Con contacto SIP" />
            <Metric title="Llamadas activas" value={activeCallItems.length} detail="Calculadas desde eventos AMI" />
            <Metric title="Canales activos" value={summary.active_channels ?? (monitor?.channels?.length ?? '—')} detail="Canales detectados" />
          </div>
        </section>

        {errors.length > 0 && (
          <section className="error-panel">
            <h3>Hay consultas que no pudieron completarse</h3>
            {errors.map((error) => <p key={error}>{error}</p>)}
          </section>
        )}

        <section className="section" id="extensiones">
          <div className="section-heading">
            <div>
              <h2>Extensiones detectadas</h2>
              <p>
                Administra clientes SIP. La desactivación afecta búsquedas dinámicas;
                no cambia las reglas estáticas de extensions.conf.
              </p>
            </div>
            <button
              className="refresh-button"
              type="button"
              onClick={openCreateEndpoint}
              disabled={complexes.length === 0 || loading}
              title={
                complexes.length === 0
                  ? 'No hay conjuntos disponibles'
                  : 'Crear una extensión'
              }
            >
              Nueva extensión
            </button>
          </div>

          {editNotice && <p className="form-success" role="status">{editNotice}</p>}
          {endpointActionNotice && (
            <p className="form-success" role="status">{endpointActionNotice}</p>
          )}
          {endpointActionError && (
            <p className="form-error" role="alert">{endpointActionError}</p>
          )}

          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Extensión</th>
                  <th>Tipo</th>
                  <th>Registro SIP</th>
                  <th>Estado operativo</th>
                  <th>Alcance</th>
                  <th>Estado administrativo</th>
                  <th>Dispositivo</th>
                  <th>Acciones</th>
                </tr>
              </thead>
              <tbody>
               {endpoints.map((endpoint, index) => {
                  const admin = endpoint.administrative;
                  const extension =
                    admin?.extension ??
                    endpoint.endpoint_id ??
                    endpoint.contacts?.[0]?.Endpoint ??
                    '—';
                  const rowId =
                    admin?.id_cliente ??
                    endpoint.endpoint_id ??
                    endpoint.contacts?.[0]?.Endpoint ??
                    `${extension}-${index}`;
                  const pending = endpointActionId === admin?.id_cliente;

                  return (
                    <Fragment key={rowId}>
                      <tr>
                        <td>{extension}</td>
                        <td>{admin?.tipo ?? 'No administrada'}</td>
                        <td>{registrationLabel(endpoint.asterisk?.registration_status)}</td>
                        <td>
                          <CallState label={getEndpointCallState(endpoint, activeCallItems)} />
                        </td>
                        <td>{reachabilityLabel(endpoint.asterisk?.reachability_status)}</td>
                        <td>
                          {admin?.enabled == null
                            ? '—'
                            : admin.enabled
                              ? 'Habilitado'
                              : 'Deshabilitado'}
                        </td>
                        <td>
                          {admin?.nombre_equipo
                            ? `${admin.nombre_equipo} (${admin.id_equipo})`
                            : deviceStateLabel(endpoint.asterisk?.device_state)}
                        </td>
                        <td>
                          <div className="endpoint-actions">
                            <button
                              className="action-button"
                              type="button"
                              onClick={() => setExpandedEndpointId(
                                expandedEndpointId === rowId ? null : rowId,
                              )}
                              aria-expanded={expandedEndpointId === rowId}
                            >
                              {expandedEndpointId === rowId ? 'Ocultar' : 'Detalles SIP'}
                            </button>
                            {admin?.tipo === 'client' && (
                              <>
                              <button
                                className="action-button"
                                type="button"
                                onClick={() => startEditing(endpoint)}
                                disabled={!endpoint.sip_configuration || pending}
                                title={
                                  endpoint.sip_configuration
                                    ? 'Editar extensión'
                                    : 'La configuración SIP está incompleta'
                                }
                              >
                                Editar
                              </button>
                              <button
                                className="action-button"
                                type="button"
                                onClick={() => updateEndpointStatus(endpoint)}
                                disabled={pending}
                              >
                                {admin.enabled ? 'Deshabilitar' : 'Habilitar'}
                              </button>
                              <button
                                className="action-button action-button-danger"
                                type="button"
                                onClick={() => deleteEndpoint(endpoint)}
                                disabled={pending}
                              >
                                Eliminar
                              </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                      {expandedEndpointId === rowId && (
                        <tr className="details-row">
                          <td colSpan="8">
                            <div className="endpoint-details">
                              <div>
                                <h3>Configuración SIP</h3>
                                <dl>
                                  <dt>Transporte</dt>
                                  <dd>{endpoint.sip_configuration?.transport ?? '—'}</dd>
                                  <dt>Usuario</dt>
                                  <dd>{endpoint.sip_configuration?.username ?? '—'}</dd>
                                  <dt>Tipo de autenticación</dt>
                                  <dd>{endpoint.sip_configuration?.auth_type ?? '—'}</dd>
                                  <dt>Contexto</dt>
                                  <dd>{endpoint.sip_configuration?.context ?? '—'}</dd>
                                  <dt>Caller ID</dt>
                                  <dd>{endpoint.sip_configuration?.callerid ?? '—'}</dd>
                                  <dt>Códecs</dt>
                                  <dd>{endpoint.sip_configuration?.allow ?? '—'}</dd>
                                  <dt>Contactos máximos</dt>
                                  <dd>{endpoint.sip_configuration?.max_contacts ?? '—'}</dd>
                                  <dt>WebRTC</dt>
                                  <dd>{endpoint.sip_configuration?.webrtc ?? '—'}</dd>
                                  <dt>Cifrado de medios</dt>
                                  <dd>{endpoint.sip_configuration?.media_encryption ?? '—'}</dd>
                                  <dt>Eliminar contacto anterior</dt>
                                  <dd>{endpoint.sip_configuration?.remove_existing ?? '—'}</dd>
                                </dl>
                              </div>
                              <div>
                                <h3>Asignación administrativa</h3>
                                <dl>
                                  <dt>Conjunto</dt>
                                  <dd>{admin?.nombre_conjunto ?? admin?.id_conjunto ?? '—'}</dd>
                                  <dt>Residente</dt>
                                  <dd>
                                    {[admin?.nombres, admin?.apellidos]
                                      .filter(Boolean)
                                      .join(' ') || '—'}
                                  </dd>
                                  <dt>Unidad habitacional</dt>
                                  <dd>{admin?.id_unidad_habitacional ?? '—'}</dd>
                                  <dt>Equipo</dt>
                                  <dd>
                                    {admin?.nombre_equipo
                                      ? `${admin.nombre_equipo} (${admin.id_equipo})`
                                      : admin?.id_equipo ?? '—'}
                                  </dd>
                                </dl>
                              </div>
                              <div>
                                <h3>Dispositivo Asterisk</h3>
                                <dl>
                                  <dt>Estado</dt>
                                  <dd>{deviceStateLabel(endpoint.asterisk?.device_state)}</dd>
                                  <dt>Canales activos</dt>
                                  <dd>{endpoint.asterisk?.active_channels ?? '—'}</dd>
                                  <dt>Registro SIP</dt>
                                  <dd>{registrationLabel(endpoint.asterisk?.registration_status)}</dd>
                                  <dt>Alcance</dt>
                                  <dd>{reachabilityLabel(endpoint.asterisk?.reachability_status)}</dd>
                                </dl>
                              </div>
                              <div>
                                <h3>Contactos registrados</h3>
                                {endpoint.contacts?.length ? (
                                  <ul className="contact-list">
                                    {endpoint.contacts.map((contact, contactIndex) => (
                                      <li key={`${contact.Uri ?? contact.Contact ?? 'contact'}-${contactIndex}`}>
                                        {Object.entries(contact).map(([field, value]) => (
                                          <span key={field}>{field}: {value}</span>
                                        ))}
                                      </li>
                                    ))}
                                  </ul>
                                ) : (
                                  <p>Sin contactos SIP registrados.</p>
                                )}
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
                {endpoints.length === 0 && (
                  <tr>
                    <td colSpan="8" className="empty-state">
                      {loading ? 'Consultando extensiones...' : 'No hay extensiones para mostrar.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section" id="conjuntos">
          <div className="section-heading">
            <div>
              <h2>Conjuntos y equipos</h2>
              <p>
                Los equipos pertenecen a un conjunto y solo pueden asignarse a una
                extensión a la vez.
              </p>
            </div>
            <button
              className="refresh-button"
              type="button"
              onClick={openCreateComplex}
            >
              Nuevo conjunto
            </button>
          </div>
          {complexError && <p className="form-error" role="alert">{complexError}</p>}
          {equipmentError && !equipmentForm && (
            <p className="form-error" role="alert">{equipmentError}</p>
          )}
          {complexes.map((complex) => {
            const complexEquipment = equipment.filter(
              (item) => item.id_conjunto === complex.id_conjunto,
            );
            return (
              <article className="service-card" key={complex.id_conjunto}>
                <div>
                  <span className="service-label">
                    {complex.id_hex === '0000' ? 'CENTRAL INTERNA' : `ID HEX ${complex.id_hex}`}
                  </span>
                  <strong>{complex.nombre}</strong>
                  <small className="service-detail">{complex.id_conjunto}</small>
                </div>
                <div className="endpoint-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => openCreateEquipment(complex.id_conjunto)}
                  >
                    Agregar equipo
                  </button>
                  {complex.id_hex !== '0000' && (
                    <button
                      className="action-button action-button-danger"
                      type="button"
                      onClick={() => deleteComplex(complex)}
                    >
                      Eliminar conjunto
                    </button>
                  )}
                </div>
                <div className="table-container">
                  <table>
                    <thead>
                      <tr>
                        <th>ID de equipo</th>
                        <th>Nombre</th>
                        <th>Detalle</th>
                        <th>Asignación</th>
                        <th>Acciones</th>
                      </tr>
                    </thead>
                    <tbody>
                      {complexEquipment.map((item) => (
                        <tr key={`${item.id_conjunto}:${item.id_equipo}`}>
                          <td>{item.id_equipo}</td>
                          <td>{item.nombre}</td>
                          <td>{item.detalle || '—'}</td>
                          <td>
                            {item.asignado
                              ? `Asignado a ${item.id_cliente}`
                              : 'Disponible'}
                          </td>
                          <td>
                            <div className="endpoint-actions">
                              <button
                                className="action-button"
                                type="button"
                                onClick={() => openEditEquipment(item)}
                              >
                                Editar
                              </button>
                              <button
                                className="action-button action-button-danger"
                                type="button"
                                onClick={() => deleteEquipment(item)}
                                disabled={item.asignado}
                                title={
                                  item.asignado
                                    ? 'Desasigna el equipo antes de eliminarlo'
                                    : 'Eliminar equipo'
                                }
                              >
                                Eliminar
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                      {complexEquipment.length === 0 && (
                        <tr>
                          <td colSpan="5" className="empty-state">
                            No hay equipos registrados en este conjunto.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </article>
            );
          })}
          {complexes.length === 0 && (
            <p className="empty-state">No hay conjuntos disponibles.</p>
          )}
        </section>

        <section className="section" id="residentes">
          <div className="section-heading">
            <div>
              <h2>Residentes</h2>
              <p>
                Registra los datos del residente aquí y selecciónalo por nombre
                al crear una extensión.
              </p>
            </div>
            <button
              className="refresh-button"
              type="button"
              onClick={openCreateResident}
              disabled={complexes.length === 0}
            >
              Nuevo residente
            </button>
          </div>
          {residentError && !residentForm && (
            <p className="form-error" role="alert">{residentError}</p>
          )}
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Residente</th>
                  <th>ID de residente</th>
                  <th>Conjunto</th>
                  <th>Unidad habitacional</th>
                  <th>Extensiones asociadas</th>
                  <th>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {residents.map((resident) => (
                  <tr key={`${resident.id_conjunto}:${resident.id_residente}`}>
                    <td>{`${resident.nombres} ${resident.apellidos}`}</td>
                    <td>{resident.id_residente}</td>
                    <td>{resident.nombre_conjunto}</td>
                    <td>{resident.id_unidad_habitacional || '—'}</td>
                    <td>{resident.extensiones_asociadas}</td>
                    <td>
                      <div className="endpoint-actions">
                        <button
                          className="action-button"
                          type="button"
                          onClick={() => openEditResident(resident)}
                        >
                          Editar
                        </button>
                        <button
                          className="action-button action-button-danger"
                          type="button"
                          onClick={() => deleteResident(resident)}
                          disabled={resident.extensiones_asociadas > 0}
                          title={
                            resident.extensiones_asociadas > 0
                              ? 'No se puede eliminar un residente asociado a extensiones'
                              : 'Eliminar residente'
                          }
                        >
                          Eliminar
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {residents.length === 0 && (
                  <tr>
                    <td colSpan="6" className="empty-state">
                      No hay residentes registrados.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section" id="llamadas">
          <div className="section-heading">
            <div>
              <h2>Monitoreo y control de llamadas</h2>
              <p>
                El estado de llamada es independiente del registro SIP. Los eventos AMI
                actualizan la vista y la duración se refresca mientras haya llamadas.
              </p>
            </div>
            <button
              className="refresh-button"
              type="button"
              onClick={openOriginateForm}
              disabled={
                !amiConnected ||
                originOptions.length === 0 ||
                !hasRoutableDestination
              }
              title={
                !amiConnected
                  ? 'AMI no está conectado'
                  : originOptions.length === 0
                    ? 'Se necesita una extensión registrada como origen'
                    : !hasRoutableDestination
                      ? 'Se necesitan dos extensiones del mismo conjunto'
                      : 'Originar una llamada'
              }
            >
              Originar llamada
            </button>
          </div>

          {callNotice && <p className="form-success" role="status">{callNotice}</p>}
          {callError && <p className="form-error" role="alert">{callError}</p>}

          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Origen</th>
                  <th>Destino</th>
                  <th>Estado</th>
                  <th>Duración</th>
                  <th>Canales</th>
                  <th>Control</th>
                </tr>
              </thead>
              <tbody>
                {activeCallItems.map((call) => {
                  const controllableChannels = (
                    Array.isArray(call.channels) ? call.channels : []
                  ).filter((channel) =>
                    /^PJSIP\/[A-Za-z0-9_.-]+-[A-Fa-f0-9]+$/.test(channel),
                  );

                  return (
                    <tr key={call.linkedid}>
                      <td>{call.caller ?? '—'}</td>
                      <td>{call.destination ?? '—'}</td>
                      <td>
                        <CallState
                          label={call.status === 'answered' ? 'En llamada' : 'Timbrando'}
                        />
                      </td>
                      <td>{call.duration ?? '00:00:00'}</td>
                      <td>
                        {call.channels?.length
                          ? call.channels.join(', ')
                          : '—'}
                      </td>
                      <td>
                        {controllableChannels.length > 0 ? (
                          <div className="endpoint-actions">
                            {controllableChannels.map((channel) => (
                              <button
                                className="action-button action-button-danger"
                                type="button"
                                key={channel}
                                onClick={() => hangupChannel(channel)}
                                disabled={
                                  !amiConnected || callActionChannel === channel
                                }
                                title={channel}
                              >
                                {callActionChannel === channel ? 'Colgando...' : 'Colgar'}
                              </button>
                            ))}
                          </div>
                        ) : (
                          'Sin canales PJSIP controlables'
                        )}
                      </td>
                    </tr>
                  );
                })}
                {activeCallItems.length === 0 && (
                  <tr>
                    <td colSpan="6" className="empty-state">
                      {!amiConnected
                        ? 'AMI no está conectado.'
                        : 'No hay llamadas activas.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section" id="historial">
          <div className="section-heading">
            <div>
              <h2>Historial de llamadas</h2>
              <p>
                Historial persistente de llamadas finalizadas, almacenado en
                PostgreSQL. Se muestran las últimas 5 llamadas registradas.
              </p>
            </div>
            <button
              className="action-button"
              type="button"
              onClick={refreshCallHistory}
            >
              Actualizar historial
            </button>
          </div>
          {callHistoryError && (
            <p className="form-error" role="alert">
              No se pudo cargar el historial: {callHistoryError}
            </p>
          )}
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Extensión que llama</th>
                  <th>Extensión destino</th>
                  <th>Fecha y hora</th>
                  <th>Duración</th>
                </tr>
              </thead>
              <tbody>
                {callHistory.slice(0, 5).map((call, index) => (
                  <tr key={`${call.linkedid}-${index}`}>
                    <td>{call.caller ?? '—'}</td>
                    <td>{call.destination ?? '—'}</td>
                    <td>{formatCallDateTime(call.started_at)}</td>
                    <td>{call.duration ?? '00:00:00'}</td>
                  </tr>
                ))}
                {callHistory.length === 0 && (
                  <tr>
                    <td colSpan="4" className="empty-state">
                      {callHistoryError
                        ? 'No se pudo consultar el historial.'
                        : 'Todavía no hay llamadas finalizadas registradas en PostgreSQL.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="section" id="dialplan">
          <div className="section-heading">
            <div>
              <h2>Reglas del dialplan realtime</h2>
              <p>Reglas almacenadas en PostgreSQL, ordenadas por contexto y prioridad.</p>
            </div>
            <button
              className="refresh-button"
              type="button"
              onClick={openCreateRule}
            >
              Nueva regla
            </button>
          </div>
          <p className="form-hint">
            Este administrador modifica la tabla realtime <code>extensions</code>.
            Las reglas estáticas de <code>extensions.conf</code> no se muestran ni se cambian aquí.
            Asterisk aún no tiene conectada esta tabla para ejecutar sus reglas.
          </p>
          {ruleError && <p className="form-error" role="alert">{ruleError}</p>}

          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Contexto</th>
                  <th>Extensión / patrón</th>
                  <th>Prioridad</th>
                  <th>Aplicación</th>
                  <th>Parámetros</th>
                  <th>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {dialplanRules.map((rule) => (
                  <tr key={rule.id}>
                    <td>{rule.context}</td>
                    <td>{rule.exten}</td>
                    <td>{rule.priority}</td>
                    <td>{rule.app}</td>
                    <td>{rule.appdata || '—'}</td>
                    <td>
                      <div className="endpoint-actions">
                        <button
                          className="action-button"
                          type="button"
                          onClick={() => openEditRule(rule)}
                        >
                          Editar
                        </button>
                        <button
                          className="action-button action-button-danger"
                          type="button"
                          onClick={() => deleteRule(rule)}
                          disabled={ruleActionId === rule.id}
                        >
                          Eliminar
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {dialplanRules.length === 0 && (
                  <tr>
                    <td colSpan="6" className="empty-state">
                      No hay reglas realtime para mostrar.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        {complexForm && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="create-complex-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="create-complex-title">Crear conjunto</h2>
                  <p>El identificador hexadecimal se asignará automáticamente.</p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setComplexForm(null)}
                  disabled={complexSaving}
                >
                  Cerrar
                </button>
              </div>
              <form className="edit-form" onSubmit={createComplex}>
                <div className="form-grid">
                  <label className="field-group">
                    ID de conjunto
                    <input
                      name="id_conjunto"
                      value={complexForm.id_conjunto}
                      onChange={(event) =>
                        setComplexForm((current) => ({
                          ...current,
                          [event.target.name]: event.target.value,
                        }))
                      }
                      maxLength="40"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Nombre
                    <input
                      name="nombre"
                      value={complexForm.nombre}
                      onChange={(event) =>
                        setComplexForm((current) => ({
                          ...current,
                          [event.target.name]: event.target.value,
                        }))
                      }
                      maxLength="100"
                      required
                    />
                  </label>
                </div>
                {complexError && <p className="form-error" role="alert">{complexError}</p>}
                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setComplexForm(null)}
                    disabled={complexSaving}
                  >
                    Cancelar
                  </button>
                  <button className="refresh-button" type="submit" disabled={complexSaving}>
                    {complexSaving ? 'Creando...' : 'Crear conjunto'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        {residentForm && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="resident-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="resident-title">
                    {residentForm.mode === 'create'
                      ? 'Crear residente'
                      : 'Editar residente'}
                  </h2>
                  <p>
                    {residentForm.mode === 'create'
                      ? 'El ID debe ser único dentro del conjunto.'
                      : residentForm.id_residente}
                  </p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setResidentForm(null)}
                  disabled={residentSaving}
                >
                  Cerrar
                </button>
              </div>
              <form className="edit-form" onSubmit={saveResident}>
                <div className="form-grid">
                  {residentForm.mode === 'create' && (
                    <>
                      <label className="field-group">
                        Conjunto
                        <select
                          name="id_conjunto"
                          value={residentForm.form.id_conjunto}
                          onChange={updateResidentField}
                          required
                        >
                          {complexes.map((complex) => (
                            <option
                              key={complex.id_conjunto}
                              value={complex.id_conjunto}
                            >
                              {complex.nombre}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="field-group">
                        ID de residente
                        <input
                          name="id_residente"
                          value={residentForm.form.id_residente}
                          onChange={updateResidentField}
                          maxLength="40"
                          required
                        />
                      </label>
                    </>
                  )}
                  <label className="field-group">
                    Nombres
                    <input
                      name="nombres"
                      value={residentForm.form.nombres}
                      onChange={updateResidentField}
                      maxLength="100"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Apellidos
                    <input
                      name="apellidos"
                      value={residentForm.form.apellidos}
                      onChange={updateResidentField}
                      maxLength="100"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Unidad habitacional
                    <input
                      name="id_unidad_habitacional"
                      value={residentForm.form.id_unidad_habitacional}
                      onChange={updateResidentField}
                      maxLength="40"
                    />
                  </label>
                </div>
                {residentError && (
                  <p className="form-error" role="alert">{residentError}</p>
                )}
                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setResidentForm(null)}
                    disabled={residentSaving}
                  >
                    Cancelar
                  </button>
                  <button
                    className="refresh-button"
                    type="submit"
                    disabled={residentSaving}
                  >
                    {residentSaving ? 'Guardando...' : 'Guardar'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        {equipmentForm && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="equipment-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="equipment-title">
                    {equipmentForm.mode === 'create' ? 'Agregar equipo' : 'Editar equipo'}
                  </h2>
                  <p>
                    {complexes.find(
                      (item) => item.id_conjunto === equipmentForm.id_conjunto,
                    )?.nombre ?? equipmentForm.id_conjunto}
                  </p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setEquipmentForm(null)}
                  disabled={equipmentSaving}
                >
                  Cerrar
                </button>
              </div>
              <form className="edit-form" onSubmit={saveEquipment}>
                <div className="form-grid">
                  {equipmentForm.mode === 'create' && (
                    <label className="field-group">
                      ID de equipo
                      <input
                        name="id_equipo"
                        value={equipmentForm.id_equipo}
                        onChange={(event) =>
                          setEquipmentForm((current) => ({
                            ...current,
                            id_equipo: event.target.value,
                          }))
                        }
                        maxLength="100"
                        required
                      />
                    </label>
                  )}
                  <label className="field-group">
                    Nombre
                    <input
                      name="nombre"
                      value={equipmentForm.form.nombre}
                      onChange={updateEquipmentField}
                      maxLength="100"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Detalle
                    <input
                      name="detalle"
                      value={equipmentForm.form.detalle}
                      onChange={updateEquipmentField}
                      maxLength="500"
                    />
                  </label>
                </div>
                {equipmentError && <p className="form-error" role="alert">{equipmentError}</p>}
                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setEquipmentForm(null)}
                    disabled={equipmentSaving}
                  >
                    Cancelar
                  </button>
                  <button
                    className="refresh-button"
                    type="submit"
                    disabled={
                      equipmentSaving ||
                      (equipmentForm.mode === 'edit' &&
                        equipmentForm.form.nombre.trim() === equipmentForm.initial.nombre &&
                        (equipmentForm.form.detalle.trim() || null) ===
                          equipmentForm.initial.detalle)
                    }
                  >
                    {equipmentSaving ? 'Guardando...' : 'Guardar'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        {editingEndpoint && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="edit-endpoint-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="edit-endpoint-title">Editar extensión</h2>
                  <p>{editingEndpoint.id_cliente}</p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setEditingEndpoint(null)}
                  disabled={savingEndpoint}
                  aria-label="Cerrar formulario"
                >
                  Cerrar
                </button>
              </div>

              <form className="edit-form" onSubmit={saveEndpoint}>
                <div className="form-grid">
                  <label className="field-group">
                    Residente
                    <select
                      name="id_residente"
                      value={editingEndpoint.form.id_residente}
                      onChange={updateEditingField}
                    >
                      <option value="">Sin residente</option>
                      {residents
                        .filter(
                          (resident) =>
                            resident.id_conjunto === editingEndpoint.id_conjunto,
                        )
                        .map((resident) => (
                          <option
                            key={resident.id_residente}
                            value={resident.id_residente}
                          >
                            {[resident.nombres, resident.apellidos]
                              .filter(Boolean)
                              .join(' ')}
                            {resident.id_unidad_habitacional
                              ? ` · ${resident.id_unidad_habitacional}`
                              : ''}
                          </option>
                        ))}
                    </select>
                    {!residents.some(
                      (resident) =>
                        resident.id_conjunto === editingEndpoint.id_conjunto,
                    ) && (
                      <small>No hay residentes en este conjunto.</small>
                    )}
                  </label>
                  <label className="field-group">
                    Equipo asociado
                    <select
                      name="id_equipo"
                      value={editingEndpoint.form.id_equipo}
                      onChange={updateEditingField}
                    >
                      <option value="">Sin equipo asociado</option>
                      {equipment
                        .filter(
                          (item) =>
                            item.id_conjunto === editingEndpoint.id_conjunto &&
                            (!item.asignado ||
                              item.id_equipo === editingEndpoint.initial.id_equipo),
                        )
                        .map((item) => (
                          <option key={item.id_equipo} value={item.id_equipo}>
                            {item.nombre}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label className="field-group">
                    Transporte
                    <select
                      name="transport"
                      value={editingEndpoint.form.transport}
                      onChange={updateEditingField}
                      required
                    >
                      <option value="udp">UDP</option>
                      <option value="ws">WebSocket</option>
                    </select>
                  </label>
                  <label className="field-group">
                    Contexto
                    <input
                      name="context"
                      value={editingEndpoint.form.context}
                      onChange={updateEditingField}
                      maxLength="40"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Contactos máximos
                    <input
                      name="max_contacts"
                      type="number"
                      value={editingEndpoint.form.max_contacts}
                      onChange={updateEditingField}
                      min="1"
                      max="20"
                      step="1"
                      required
                    />
                  </label>
                </div>

                <p className="form-hint">
                  Las credenciales SIP no se modifican.
                </p>
                {editError && <p className="form-error" role="alert">{editError}</p>}

                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setEditingEndpoint(null)}
                    disabled={savingEndpoint}
                  >
                    Cancelar
                  </button>
                  <button
                    className="refresh-button"
                    type="submit"
                    disabled={
                      savingEndpoint ||
                      Object.keys(makeEndpointPatch(editingEndpoint)).length === 0
                    }
                  >
                    {savingEndpoint ? 'Guardando...' : 'Guardar cambios'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        {createForm && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="create-endpoint-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="create-endpoint-title">Crear extensión</h2>
                  <p>
                    La extensión y la contraseña SIP se generarán automáticamente
                    para el conjunto seleccionado.
                  </p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setCreateForm(null)}
                  disabled={createSaving}
                >
                  Cerrar
                </button>
              </div>
              <form className="edit-form" onSubmit={createEndpoint}>
                <div className="form-grid">
                  <label className="field-group">
                    Conjunto
                    <select
                      name="id_conjunto"
                      value={createForm.id_conjunto}
                      onChange={updateCreateField}
                      required
                    >
                      {complexes.map((complex) => (
                        <option key={complex.id_conjunto} value={complex.id_conjunto}>
                          {complex.nombre}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field-group">
                    Residente
                    <select
                      name="id_residente"
                      value={createForm.id_residente}
                      onChange={updateCreateField}
                      required
                    >
                      <option value="">Selecciona un residente</option>
                      {residents
                        .filter(
                          (resident) =>
                            resident.id_conjunto === createForm.id_conjunto,
                        )
                        .map((resident) => (
                          <option
                            key={resident.id_residente}
                            value={resident.id_residente}
                          >
                            {[resident.nombres, resident.apellidos]
                              .filter(Boolean)
                              .join(' ')}
                            {resident.id_unidad_habitacional
                              ? ` · ${resident.id_unidad_habitacional}`
                              : ''}
                          </option>
                        ))}
                    </select>
                    {!residents.some(
                      (resident) =>
                        resident.id_conjunto === createForm.id_conjunto,
                    ) && (
                      <small>
                        No hay residentes en este conjunto. Puedes crear uno en
                        la pestaña Residentes.
                      </small>
                    )}
                  </label>
                  <label className="field-group">
                    Equipo asociado
                    <select
                      name="id_equipo"
                      value={createForm.id_equipo}
                      onChange={updateCreateField}
                    >
                      <option value="">Sin equipo asociado</option>
                      {equipment
                        .filter(
                          (item) =>
                            item.id_conjunto === createForm.id_conjunto &&
                            !item.asignado,
                        )
                        .map((item) => (
                          <option key={item.id_equipo} value={item.id_equipo}>
                            {item.nombre}
                          </option>
                        ))}
                    </select>
                    {!equipment.some(
                      (item) =>
                        item.id_conjunto === createForm.id_conjunto &&
                        !item.asignado,
                    ) && (
                      <small>
                        No hay equipos disponibles en este conjunto. Puedes
                        continuar sin asociar un equipo.
                      </small>
                    )}
                  </label>
                  <label className="field-group">
                    Transporte
                    <select
                      name="transport"
                      value={createForm.transport}
                      onChange={updateCreateField}
                      required
                    >
                      <option value="udp">UDP</option>
                      <option value="ws">WebSocket</option>
                    </select>
                  </label>
                  <label className="field-group">
                    Contexto
                    <input
                      name="context"
                      value={createForm.context}
                      onChange={updateCreateField}
                      maxLength="40"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Contactos máximos
                    <input
                      name="max_contacts"
                      type="number"
                      value={createForm.max_contacts}
                      onChange={updateCreateField}
                      min="1"
                      max="20"
                      step="1"
                      required
                    />
                  </label>
                </div>
                {createError && <p className="form-error" role="alert">{createError}</p>}
                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setCreateForm(null)}
                    disabled={createSaving}
                  >
                    Cancelar
                  </button>
                  <button
                    className="refresh-button"
                    type="submit"
                    disabled={createSaving || !createForm.id_residente}
                  >
                    {createSaving ? 'Creando...' : 'Crear extensión'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        {createdEndpoint && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="created-endpoint-title"
            >
              <h2 id="created-endpoint-title">
                {createdEndpoint.status === 'existing'
                  ? 'La extensión ya existía'
                  : 'Extensión creada'}
              </h2>
              <dl className="credential-list">
                <dt>Extensión asignada</dt>
                <dd><code>{createdEndpoint.extension}</code></dd>
                <dt>Identificador SIP</dt>
                <dd><code>{createdEndpoint.id}</code></dd>
                <dt>Usuario SIP</dt>
                <dd>
                  <code>{createdEndpoint.auth_username ?? 'No disponible'}</code>
                </dd>
                {createdEndpoint.password && (
                  <>
                    <dt>Contraseña SIP</dt>
                    <dd><code>{createdEndpoint.password}</code></dd>
                  </>
                )}
              </dl>
              {createdEndpoint.password ? (
                <p className="form-hint">
                  Guarda la contraseña ahora; no se volverá a mostrar.
                </p>
              ) : (
                <p className="form-hint">
                  No se muestra una contraseña para una extensión existente.
                </p>
              )}
              <div className="form-actions">
                <button
                  className="refresh-button"
                  type="button"
                  onClick={() => setCreatedEndpoint(null)}
                >
                  Cerrar
                </button>
              </div>
            </section>
          </div>
        )}

        {originateForm && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="originate-call-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="originate-call-title">Originar llamada</h2>
                  <p>Asterisk llamará al origen y después al destino.</p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setOriginateForm(null)}
                  disabled={originateSaving}
                >
                  Cerrar
                </button>
              </div>
              <form className="edit-form" onSubmit={originateCall}>
                <div className="form-grid">
                  <label className="field-group">
                    Origen registrado
                    <select
                      name="origen"
                      value={originateForm.origen}
                      onChange={updateOriginateField}
                      required
                    >
                      {originOptions.map((endpoint) => (
                        <option key={endpoint.id} value={endpoint.id}>
                          {endpoint.extension} ({endpoint.id})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field-group">
                    Destino
                    <select
                      name="destino"
                      value={originateForm.destino}
                      onChange={updateOriginateField}
                      required
                    >
                      {endpointOptions
                        .filter(
                          (endpoint) =>
                            endpoint.id !== originateForm.origen &&
                            endpointComplexPrefix(endpoint.id) ===
                              endpointComplexPrefix(originateForm.origen),
                        )
                        .map((endpoint) => (
                          <option key={endpoint.id} value={endpoint.id}>
                            {endpoint.extension} ({endpoint.id})
                          </option>
                        ))}
                    </select>
                  </label>
                  <label className="field-group">
                    Tiempo de timbrado (segundos)
                    <input
                      name="timeout"
                      type="number"
                      value={originateForm.timeout}
                      onChange={updateOriginateField}
                      min="5"
                      max="60"
                      step="1"
                      required
                    />
                  </label>
                </div>
                <p className="form-hint">
                  La API responde cuando Asterisk acepta la solicitud; no significa que
                  la llamada haya sido contestada.
                </p>
                {originateError && (
                  <p className="form-error" role="alert">{originateError}</p>
                )}
                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setOriginateForm(null)}
                    disabled={originateSaving}
                  >
                    Cancelar
                  </button>
                  <button
                    className="refresh-button"
                    type="submit"
                    disabled={
                      originateSaving ||
                      !originateForm.origen ||
                      !originateForm.destino ||
                      originateForm.origen === originateForm.destino
                    }
                  >
                    {originateSaving ? 'Enviando...' : 'Originar'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        {ruleEditor && (
          <div className="modal-backdrop">
            <section
              className="edit-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="dialplan-rule-title"
            >
              <div className="section-heading">
                <div>
                  <h2 id="dialplan-rule-title">
                    {ruleEditor.mode === 'create' ? 'Crear regla' : 'Editar regla'}
                  </h2>
                  <p>Regla realtime de Asterisk</p>
                </div>
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setRuleEditor(null)}
                  disabled={ruleSaving}
                >
                  Cerrar
                </button>
              </div>
              <form className="edit-form" onSubmit={saveRule}>
                <div className="form-grid">
                  <label className="field-group">
                    Contexto
                    <input
                      name="context"
                      value={ruleEditor.form.context}
                      onChange={updateRuleField}
                      maxLength="40"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Extensión o patrón
                    <input
                      name="exten"
                      value={ruleEditor.form.exten}
                      onChange={updateRuleField}
                      maxLength="40"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Prioridad
                    <input
                      name="priority"
                      type="number"
                      value={ruleEditor.form.priority}
                      onChange={updateRuleField}
                      min="1"
                      step="1"
                      required
                    />
                  </label>
                  <label className="field-group">
                    Aplicación
                    <select
                      name="app"
                      value={ruleEditor.form.app}
                      onChange={updateRuleField}
                      required
                    >
                      <option value="Dial">Dial</option>
                      <option value="NoOp">NoOp</option>
                      <option value="Playback">Playback</option>
                      <option value="Hangup">Hangup</option>
                    </select>
                  </label>
                  <label className="field-group">
                    Parámetros
                    <input
                      name="appdata"
                      value={ruleEditor.form.appdata}
                      onChange={updateRuleField}
                      maxLength="256"
                    />
                  </label>
                </div>
                {ruleError && <p className="form-error" role="alert">{ruleError}</p>}
                <div className="form-actions">
                  <button
                    className="action-button"
                    type="button"
                    onClick={() => setRuleEditor(null)}
                    disabled={ruleSaving}
                  >
                    Cancelar
                  </button>
                  <button
                    className="refresh-button"
                    type="submit"
                    disabled={
                      ruleSaving ||
                      (ruleEditor.mode === 'edit' &&
                        Object.keys(makeDialplanPatch(ruleEditor)).length === 0)
                    }
                  >
                    {ruleSaving
                      ? 'Guardando...'
                      : ruleEditor.mode === 'create'
                        ? 'Crear regla'
                        : 'Guardar cambios'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        )}

        <footer className="page-footer">
          <span>Asterisk Project · Panel de administración</span>
          <span>
            {lastUpdate ? `Última consulta: ${lastUpdate.toLocaleTimeString()}` : 'Esperando primera consulta'}
          </span>
        </footer>
      </main>
    </div>
  );
}

function LoginScreen({ onLogin, initialError }) {
  const [form, setForm] = useState({ username: '', password: '' });
  const [error, setError] = useState(initialError);
  const [saving, setSaving] = useState(false);

  useEffect(() => setError(initialError), [initialError]);

  async function submit(event) {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      await onLogin(form);
    } catch (loginError) {
      setError(loginError.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="auth-screen">
      <section className="auth-card">
        <div className="brand">
          <div className="brand-icon">A</div>
          <div>
            <strong>ASTERISK 24</strong>
            <span>Administration Panel</span>
          </div>
        </div>
        <p className="eyebrow">ACCESO SEGURO</p>
        <h1>Iniciar sesión</h1>
        <p>Ingresa con la cuenta del panel que te asignó el administrador.</p>
        <form className="edit-form" onSubmit={submit}>
          <label className="field-group">
            Usuario
            <input
              value={form.username}
              onChange={(event) =>
                setForm((current) => ({ ...current, username: event.target.value }))
              }
              autoComplete="username"
              required
            />
          </label>
          <label className="field-group">
            Contraseña
            <input
              type="password"
              value={form.password}
              onChange={(event) =>
                setForm((current) => ({ ...current, password: event.target.value }))
              }
              autoComplete="current-password"
              required
            />
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="refresh-button" type="submit" disabled={saving}>
            {saving ? 'Ingresando...' : 'Ingresar'}
          </button>
        </form>
      </section>
    </main>
  );
}

function EquipmentDashboard({ user, onLogout, logoutError }) {
  const [complexes, setComplexes] = useState([]);
  const [selectedComplex, setSelectedComplex] = useState('');
  const [equipment, setEquipment] = useState([]);
  const [form, setForm] = useState(null);
  const [loadingComplexes, setLoadingComplexes] = useState(true);
  const [loadingEquipment, setLoadingEquipment] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    requestJson('/complex/list')
      .then((result) => {
        if (active) setComplexes(Array.isArray(result) ? result : []);
      })
      .catch((loadError) => {
        if (active) setError(loadError.message);
      })
      .finally(() => {
        if (active) setLoadingComplexes(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedComplex) {
      setEquipment([]);
      return undefined;
    }

    let active = true;
    setLoadingEquipment(true);
    setError('');
    requestJson(`/endpoints/equipos?id_conjunto=${encodeURIComponent(selectedComplex)}`)
      .then((result) => {
        if (active) setEquipment(Array.isArray(result) ? result : []);
      })
      .catch((loadError) => {
        if (active) {
          setEquipment([]);
          setError(loadError.message);
        }
      })
      .finally(() => {
        if (active) setLoadingEquipment(false);
      });
    return () => {
      active = false;
    };
  }, [selectedComplex]);

  function openCreate() {
    setError('');
    setNotice('');
    setForm({ mode: 'create', id_equipo: '', nombre: '', detalle: '' });
  }

  function openEdit(item) {
    setError('');
    setNotice('');
    setForm({
      mode: 'edit',
      id_equipo: item.id_equipo,
      nombre: item.nombre,
      detalle: item.detalle ?? '',
    });
  }

  async function saveEquipment(event) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setNotice('');
    const creating = form.mode === 'create';
    try {
      await requestJson(
        creating
          ? '/endpoints/equipos'
          : `/endpoints/equipos/${encodeURIComponent(form.id_equipo)}?id_conjunto=${encodeURIComponent(selectedComplex)}`,
        {
          method: creating ? 'POST' : 'PATCH',
          body: creating
            ? {
                id_equipo: form.id_equipo.trim(),
                id_conjunto: selectedComplex,
                nombre: form.nombre.trim(),
                detalle: form.detalle.trim() || null,
              }
            : {
                nombre: form.nombre.trim(),
                detalle: form.detalle.trim() || null,
              },
        },
      );
      setForm(null);
      setNotice(creating ? 'Equipo creado.' : 'Equipo actualizado.');
      const result = await requestJson(
        `/endpoints/equipos?id_conjunto=${encodeURIComponent(selectedComplex)}`,
      );
      setEquipment(Array.isArray(result) ? result : []);
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setSaving(false);
    }
  }

  async function deleteEquipment(item) {
    if (
      !window.confirm(
        `¿Eliminar el equipo ${item.nombre} (${item.id_equipo})?`,
      )
    ) {
      return;
    }
    setError('');
    setNotice('');
    try {
      await requestJson(
        `/endpoints/equipos/${encodeURIComponent(item.id_equipo)}?id_conjunto=${encodeURIComponent(selectedComplex)}`,
        { method: 'DELETE' },
      );
      setEquipment((current) =>
        current.filter((equipmentItem) => equipmentItem.id_equipo !== item.id_equipo),
      );
      setNotice('Equipo eliminado.');
    } catch (deleteError) {
      setError(deleteError.message);
    }
  }

  return (
    <main className="equipment-portal">
      <header className="equipment-portal-header">
        <div className="brand">
          <div className="brand-icon">A</div>
          <div>
            <strong>ASTERISK 24</strong>
            <span>Perfil Equipos</span>
          </div>
        </div>
        <div className="topbar-actions">
          <span className="signed-in-user">{user.username}</span>
          <button className="action-button" type="button" onClick={onLogout}>
            Cerrar sesión
          </button>
        </div>
      </header>
      {logoutError && <p className="form-error" role="alert">{logoutError}</p>}

      <section className="welcome">
        <div>
          <p className="eyebrow">ADMINISTRACIÓN DE EQUIPOS</p>
          <h1>Equipos del conjunto</h1>
          <p>Selecciona tu conjunto para consultar y administrar sus equipos.</p>
        </div>
      </section>

      <section className="section">
        <div className="section-heading">
          <div>
            <h2>1. Seleccionar conjunto</h2>
            <p>Tu cuenta solo tiene acceso al conjunto asignado por Admin.</p>
          </div>
        </div>
        <label className="field-group complex-select">
          Conjunto
          <select
            value={selectedComplex}
            onChange={(event) => {
              setSelectedComplex(event.target.value);
              setForm(null);
              setNotice('');
            }}
            disabled={loadingComplexes || complexes.length === 0}
          >
            <option value="">
              {loadingComplexes ? 'Cargando conjuntos...' : 'Selecciona un conjunto'}
            </option>
            {complexes.map((complex) => (
              <option key={complex.id_conjunto} value={complex.id_conjunto}>
                {complex.nombre} · {complex.id_hex}
              </option>
            ))}
          </select>
        </label>
        {complexes.length === 0 && !loadingComplexes && (
          <p className="form-error">Tu cuenta no tiene un conjunto asignado.</p>
        )}
      </section>

      {selectedComplex && (
        <section className="section">
          <div className="section-heading">
            <div>
              <h2>2. Administrar equipos</h2>
              <p>
                {complexes.find((complex) => complex.id_conjunto === selectedComplex)?.nombre}
              </p>
            </div>
            <button
              className="refresh-button"
              type="button"
              onClick={openCreate}
              disabled={loadingEquipment}
            >
              Agregar equipo
            </button>
          </div>
          {error && <p className="form-error" role="alert">{error}</p>}
          {notice && <p className="form-success" role="status">{notice}</p>}
          {form && (
            <form className="equipment-inline-form" onSubmit={saveEquipment}>
              <div className="form-grid">
                <label className="field-group">
                  ID de equipo
                  <input
                    value={form.id_equipo}
                    onChange={(event) =>
                      setForm((current) => ({
                        ...current,
                        id_equipo: event.target.value,
                      }))
                    }
                    disabled={form.mode === 'edit'}
                    maxLength="100"
                    required
                  />
                </label>
                <label className="field-group">
                  Nombre
                  <input
                    value={form.nombre}
                    onChange={(event) =>
                      setForm((current) => ({
                        ...current,
                        nombre: event.target.value,
                      }))
                    }
                    maxLength="100"
                    required
                  />
                </label>
                <label className="field-group">
                  Detalle
                  <input
                    value={form.detalle}
                    onChange={(event) =>
                      setForm((current) => ({
                        ...current,
                        detalle: event.target.value,
                      }))
                    }
                    maxLength="500"
                  />
                </label>
              </div>
              <div className="form-actions">
                <button
                  className="action-button"
                  type="button"
                  onClick={() => setForm(null)}
                  disabled={saving}
                >
                  Cancelar
                </button>
                <button className="refresh-button" type="submit" disabled={saving}>
                  {saving ? 'Guardando...' : 'Guardar'}
                </button>
              </div>
            </form>
          )}
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>ID de equipo</th>
                  <th>Nombre</th>
                  <th>Detalle</th>
                  <th>Asignación</th>
                  <th>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {equipment.map((item) => (
                  <tr key={item.id_equipo}>
                    <td>{item.id_equipo}</td>
                    <td>{item.nombre}</td>
                    <td>{item.detalle || '—'}</td>
                    <td>{item.asignado ? `Asignado a ${item.id_cliente}` : 'Disponible'}</td>
                    <td>
                      <div className="endpoint-actions">
                        <button
                          className="action-button"
                          type="button"
                          onClick={() => openEdit(item)}
                        >
                          Editar
                        </button>
                        <button
                          className="action-button action-button-danger"
                          type="button"
                          onClick={() => deleteEquipment(item)}
                          disabled={item.asignado}
                          title={
                            item.asignado
                              ? 'Desasigna el equipo antes de eliminarlo'
                              : 'Eliminar equipo'
                          }
                        >
                          Eliminar
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {equipment.length === 0 && (
                  <tr>
                    <td colSpan="5" className="empty-state">
                      {loadingEquipment
                        ? 'Cargando equipos...'
                        : 'No hay equipos registrados en este conjunto.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  );
}

export default function App() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState('');

  useEffect(() => {
    let active = true;

    requestJson('/auth/me')
      .then((currentUser) => {
        if (active) {
          setUser(currentUser);
          setAuthError('');
        }
      })
      .catch((error) => {
        if (active) {
          setAuthError(error.message || 'No se pudo validar el acceso al panel.');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return (
      <main className="auth-screen">
        <p>Conectando con el panel...</p>
      </main>
    );
  }

  if (authError || !user) {
    return (
      <main className="auth-screen">
        <p className="form-error" role="alert">
          {authError || 'No se pudo validar el acceso al panel.'}
        </p>
        <button
          className="refresh-button"
          type="button"
          onClick={() => window.location.reload()}
        >
          Reintentar conexión
        </button>
      </main>
    );
  }

  return <AdminDashboard />;
}
