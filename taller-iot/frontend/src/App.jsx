import React, { useEffect, useRef, useState } from "react";
import {
  CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

const OFFLINE_MS = 30000; // sin datos por 30 s => dispositivo desconectado

const hora = (iso) =>
  new Date(iso).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const horaCorta = (iso) =>
  new Date(iso).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" });

export default function App() {
  const [latest, setLatest] = useState(null);
  const [recent, setRecent] = useState([]); // del más nuevo al más antiguo
  const [alerts, setAlerts] = useState([]);
  const [tendencia, setTendencia] = useState("sin datos suficientes");
  const [config, setConfig] = useState({ tempMax: 30, nivelMin: 1 });
  const [total, setTotal] = useState(0);
  const [hourly, setHourly] = useState([]);
  const [wsOk, setWsOk] = useState(false);
  const [now, setNow] = useState(Date.now());
  const wsRef = useRef(null);

  const cargarResumen = async () => {
    try {
      const r = await (await fetch("/api/summary")).json();
      setLatest(r.latest);
      setRecent(r.recent);
      setAlerts(r.alerts);
      setTendencia(r.tendencia);
      setConfig(r.config);
      setTotal(r.totalLecturas);
    } catch (e) { /* backend caído */ }
  };

  const cargarHorario = async () => {
    try {
      const r = await (await fetch("/api/stats/hourly")).json();
      setHourly(r.items);
    } catch (e) {}
  };

  // Carga inicial + reloj (para el indicador "hace X s")
  useEffect(() => {
    cargarResumen();
    cargarHorario();
    const t = setInterval(() => setNow(Date.now()), 1000);
    const h = setInterval(cargarHorario, 30000);
    return () => { clearInterval(t); clearInterval(h); };
  }, []);

  // WebSocket con reconexión automática
  useEffect(() => {
    let cerrado = false;
    const conectar = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws`);
      wsRef.current = ws;
      ws.onopen = () => { setWsOk(true); cargarResumen(); };
      ws.onclose = () => { setWsOk(false); if (!cerrado) setTimeout(conectar, 2000); };
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "reading") {
          // al llegar un dato nuevo, refrescamos todo desde el servidor (tendencia, alertas, total)
          setLatest(msg.data);
          cargarResumen();
          cargarHorario();
        }
      };
    };
    conectar();
    return () => { cerrado = true; wsRef.current && wsRef.current.close(); };
  }, []);

  const segundos = latest ? Math.max(0, Math.round((now - new Date(latest.timestamp).getTime()) / 1000)) : null;
  const offline = segundos === null || segundos * 1000 > OFFLINE_MS;
  const enAlerta = latest && latest.alertas && latest.alertas.length > 0;
  const estado = offline ? "gris" : enAlerta ? "rojo" : "verde";
  const textoEstado = offline ? "Sin datos" : enAlerta ? "Alerta" : "Todo normal";

  const datosGrafico = [...recent].reverse().map((r) => ({
    hora: hora(r.timestamp), temperatura: r.temperatura, humedad: r.humedad,
  }));

  const flecha = tendencia === "subiendo" ? "▲" : tendencia === "bajando" ? "▼" : "▬";

  return (
    <div className="app">
      <header>
        <div>
          <h1>Monitor ESP32</h1>
          <p className="sub">
            Dispositivo: <b>{latest ? latest.deviceId : "—"}</b> · {total} lecturas guardadas
          </p>
        </div>
        <div className="estados">
          <span className={`badge ${estado}`}>● {textoEstado}</span>
          <span className={`badge ${wsOk ? "verde" : "rojo"}`}>{wsOk ? "Tiempo real activo" : "Reconectando…"}</span>
        </div>
      </header>

      {segundos !== null && (
        <p className="sub">Último dato hace {segundos} s ({latest && hora(latest.timestamp)})</p>
      )}

      <section className="cards">
        <div className={`card ${latest && latest.temperatura > config.tempMax ? "alerta" : ""}`}>
          <h3>Temperatura</h3>
          <div className="valor">{latest ? latest.temperatura.toFixed(2) : "—"} <small>°C</small></div>
          <p className="sub">Tendencia: {flecha} {tendencia}</p>
        </div>
        <div className="card">
          <h3>Humedad</h3>
          <div className="valor">{latest ? latest.humedad.toFixed(2) : "—"} <small>%</small></div>
        </div>
        <div className={`card ${latest && latest.nivelAgua <= config.nivelMin ? "alerta" : ""}`}>
          <h3>Nivel de agua</h3>
          <div className="valor">{latest ? latest.nivelPct : "—"} <small>%</small></div>
          <div className="nivel">
            {[1, 2, 3, 4].map((n) => (
              <span key={n} className={latest && latest.nivelAgua >= n ? "on" : ""} />
            ))}
          </div>
        </div>
      </section>

      <section className="panel">
        <h2>Gráfico en tiempo real (últimos 10 datos)</h2>
        <div className="grafico">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={datosGrafico}>
              <CartesianGrid strokeDasharray="3 3" stroke="#2a3350" />
              <XAxis dataKey="hora" stroke="#8b95b3" fontSize={11} />
              <YAxis stroke="#8b95b3" fontSize={11} domain={["auto", "auto"]} />
              <Tooltip contentStyle={{ background: "#141a2e", border: "1px solid #2a3350" }} />
              <Legend />
              <Line type="monotone" dataKey="temperatura" stroke="#ff7a59" strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line type="monotone" dataKey="humedad" stroke="#4cc3ff" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </section>

      <div className="dos">
        <section className="panel">
          <h2>Alertas recientes</h2>
          <p className="sub">Se activan si temperatura &gt; {config.tempMax} °C o nivel de agua ≤ {config.nivelMin * 25}%</p>
          {alerts.length === 0 ? (
            <p className="vacio">Sin alertas 🎉</p>
          ) : (
            <ul className="lista">
              {alerts.map((a, i) => (
                <li key={i} className="roja"><b>{hora(a.timestamp)}</b> {a.mensaje}</li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel">
          <h2>Promedio por hora</h2>
          {hourly.length === 0 ? (
            <p className="vacio">Aún no hay datos</p>
          ) : (
            <table>
              <thead><tr><th>Hora</th><th>Temp. prom.</th><th>Hum. prom.</th><th>Lecturas</th></tr></thead>
              <tbody>
                {[...hourly].reverse().slice(0, 8).map((h) => (
                  <tr key={h.hora}>
                    <td>{horaCorta(h.hora)}</td><td>{h.tempProm} °C</td><td>{h.humProm} %</td><td>{h.lecturas}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <section className="panel">
        <h2>Histórico (últimos 10 datos)</h2>
        <table>
          <thead><tr><th>Hora</th><th>Temperatura</th><th>Humedad</th><th>Nivel agua</th><th>Estado</th></tr></thead>
          <tbody>
            {recent.map((r, i) => (
              <tr key={i}>
                <td>{hora(r.timestamp)}</td>
                <td>{r.temperatura.toFixed(2)} °C</td>
                <td>{r.humedad.toFixed(2)} %</td>
                <td>{r.nivelPct} %</td>
                <td><span className={`dot ${r.alertas && r.alertas.length ? "rojo" : "verde"}`} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
