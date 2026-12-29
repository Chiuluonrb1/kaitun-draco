import { FormEvent, useCallback, useEffect, useState } from "react";
import { API_BASE, api, Admin, Device, AuditEvent, ScanRecord, ScreenSession, FirewallRule } from "./api";

type Identity = { id: string; email: string; role: string; mfa_enabled: boolean };
type LoginResponse = { access_token: string; token_type: string; expires_in: string };
type InviteResponse = { enrollment_token: string; expires_at: string };

export default function App() {
  const [token, setToken] = useState<string | null>(null);
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [totpCode, setTotpCode] = useState("");
  const [mfaSecret, setMfaSecret] = useState("");
  const [mfaUri, setMfaUri] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [disablePassword, setDisablePassword] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const [admins, setAdmins] = useState<Admin[]>([]);
  const [devices, setDevices] = useState<Device[]>([]);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [screenSessions, setScreenSessions] = useState<ScreenSession[]>([]);
  const [screenDeviceId, setScreenDeviceId] = useState("");
  const [firewallRules, setFirewallRules] = useState<FirewallRule[]>([]);
  const [ruleDomain, setRuleDomain] = useState("");
  const [ruleCategory, setRuleCategory] = useState("manual");
  const [ruleNote, setRuleNote] = useState("");
  const [scanDevice, setScanDevice] = useState<string | null>(null);
  const [scanRows, setScanRows] = useState<ScanRecord[]>([]);
  const [newAdminEmail, setNewAdminEmail] = useState("");
  const [newAdminPassword, setNewAdminPassword] = useState("");
  const [newAdminRole, setNewAdminRole] = useState("security_admin");
  const [invite, setInvite] = useState<InviteResponse | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async (auth: string) => {
    const [deviceRows, auditRows, sessionRows, ruleRows] = await Promise.all([
      api<Device[]>("/v1/devices", auth),
      api<AuditEvent[]>("/v1/audit?limit=50", auth),
      api<ScreenSession[]>("/v1/screen-sessions", auth),
      api<FirewallRule[]>("/v1/firewall/rules", auth)
    ]);
    setDevices(deviceRows);
    setAudit(auditRows);
    setScreenSessions(sessionRows);
    setFirewallRules(ruleRows);
    try {
      setAdmins(await api<Admin[]>("/v1/admins", auth));
    } catch {
      setAdmins([]);
    }
  }, []);

  useEffect(() => {
    if (!token) return;
    let active = true;
    Promise.all([
      api<Identity>("/v1/admin/me", token),
      refresh(token)
    ]).then(([me]) => {
      if (active) setIdentity(me);
    }).catch((reason: Error) => {
      if (active) {
        setError(reason.message);
        setToken(null);
        setIdentity(null);
      }
    });
    return () => { active = false; };
  }, [token, refresh]);

  async function handleLogin(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError("");
    try {
      const result = await api<LoginResponse>("/v1/auth/login", null, {
        method: "POST", body: JSON.stringify({ email, password, totp_code: totpCode || undefined })
      });
      setToken(result.access_token);
      setPassword("");
    } catch (reason) {
      setError((reason as Error).message);
    } finally { setBusy(false); }
  }

  async function handleLogout() {
    if (token) await api("/v1/auth/logout", token, { method: "POST" }).catch(() => undefined);
    setToken(null); setIdentity(null); setAdmins([]); setDevices([]); setAudit([]); setScreenSessions([]); setFirewallRules([]); setInvite(null);
  }

  async function createInvite() {
    if (!token) return;
    setBusy(true); setError("");
    try {
      setInvite(await api<InviteResponse>("/v1/devices/enrollment-tokens", token, {
        method: "POST", body: JSON.stringify({ expires_minutes: 15 })
      }));
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function createAdmin(event: FormEvent) {
    event.preventDefault();
    if (!token) return;
    setBusy(true); setError("");
    try {
      await api("/v1/admins", token, {
        method: "POST",
        body: JSON.stringify({ email: newAdminEmail, password: newAdminPassword, role: newAdminRole })
      });
      setNewAdminEmail(""); setNewAdminPassword("");
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }





  async function requestScreenSession() {
    if (!token || !screenDeviceId) return;
    setBusy(true); setError("");
    try {
      await api("/v1/screen-sessions", token, {
        method: "POST", body: JSON.stringify({ device_id: screenDeviceId })
      });
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function endScreenSession(sessionId: string) {
    if (!token) return;
    setBusy(true); setError("");
    try {
      await api(`/v1/screen-sessions/${sessionId}/end`, token, { method: "POST" });
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function createFirewallRule(event: FormEvent) {
    event.preventDefault();
    if (!token) return;
    setBusy(true); setError("");
    try {
      await api("/v1/firewall/rules", token, {
        method: "POST",
        body: JSON.stringify({ domain: ruleDomain, category: ruleCategory, note: ruleNote })
      });
      setRuleDomain(""); setRuleNote("");
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function toggleFirewallRule(rule: FirewallRule) {
    if (!token) return;
    try {
      await api(`/v1/firewall/rules/${rule.id}`, token, {
        method: "PATCH", body: JSON.stringify({ enabled: !rule.enabled })
      });
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
  }

  async function deleteFirewallRule(rule: FirewallRule) {
    if (!token || !window.confirm(`Xóa luật DNS cho ${rule.domain}?`)) return;
    try {
      await api(`/v1/firewall/rules/${rule.id}`, token, { method: "DELETE" });
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
  }

  async function viewScans(device: Device) {
    if (!token) return;
    try {
      const rows = await api<ScanRecord[]>(`/v1/devices/${device.id}/scans`, token);
      setScanDevice(device.display_name);
      setScanRows(rows);
    } catch (reason) { setError((reason as Error).message); }
  }

  async function resetAdminMfa(id: string) {
    if (!token || !window.confirm("Reset MFA của tài khoản này? Các phiên đăng nhập hiện tại sẽ bị thu hồi.")) return;
    try {
      await api(`/v1/admins/${id}/mfa/reset`, token, { method: "POST" });
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
  }

  async function revokeDevice(id: string) {
    if (!token || !window.confirm("Thu hồi quyền kết nối thiết bị này?")) return;
    try {
      await api(`/v1/devices/${id}`, token, { method: "DELETE" });
      await refresh(token);
    } catch (reason) { setError((reason as Error).message); }
  }


  async function beginMfa() {
    if (!token) return;
    setError("");
    try {
      const result = await api<{ secret: string; otpauth_uri: string }>("/v1/auth/mfa/setup", token, { method: "POST" });
      setMfaSecret(result.secret);
      setMfaUri(result.otpauth_uri);
    } catch (reason) { setError((reason as Error).message); }
  }

  async function confirmMfa() {
    if (!token) return;
    try {
      await api("/v1/auth/mfa/confirm", token, { method: "POST", body: JSON.stringify({ code: mfaCode }) });
      setIdentity(await api<Identity>("/v1/admin/me", token));
      setMfaSecret(""); setMfaUri(""); setMfaCode("");
    } catch (reason) { setError((reason as Error).message); }
  }

  async function disableMfa() {
    if (!token) return;
    try {
      await api("/v1/auth/mfa/disable", token, {
        method: "POST", body: JSON.stringify({ password: disablePassword, code: disableCode })
      });
      setIdentity(await api<Identity>("/v1/admin/me", token));
      setDisablePassword(""); setDisableCode("");
    } catch (reason) { setError((reason as Error).message); }
  }

  if (!token || !identity) {
    return <main className="login-shell">
      <section className="login-card">
        <div className="eyebrow">PRIVATE SECURITY CONSOLE</div>
        <h1>HRB Firewall</h1>
        <p>Đăng nhập bằng tài khoản quản trị đã được Owner tạo.</p>
        <form onSubmit={handleLogin}>
          <label>Email<input type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} required /></label>
          <label>Mật khẩu<input type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required /></label>
          <label>Mã xác thực MFA (nếu đã bật)<input inputMode="numeric" maxLength={6} value={totpCode} onChange={e => setTotpCode(e.target.value)} /></label>
          <button disabled={busy}>{busy ? "Đang xác thực..." : "Đăng nhập"}</button>
        </form>
        {error && <p className="error">{error}</p>}
        <small>API: {API_BASE} · Token chỉ lưu trong bộ nhớ phiên, không ghi localStorage.</small>
      </section>
    </main>;
  }

  const isOwner = identity.role === "owner";
  const canInvite = isOwner || identity.role === "super_admin";
  const canRevoke = canInvite;
  const canManageFirewall = ["owner", "super_admin", "security_admin"].includes(identity.role);
  const canRequestScreen = ["owner", "super_admin", "security_admin"].includes(identity.role);

  return <main className="shell">
    <header className="topbar">
      <div><div className="eyebrow">HRB PRIVATE SERVER</div><h1>Firewall Control</h1></div>
      <div className="account"><span>{identity.email}<small>{identity.role}</small></span><button className="secondary" onClick={handleLogout}>Đăng xuất</button></div>
    </header>
    {error && <div className="error banner">{error}<button className="secondary" onClick={() => setError("")}>Đóng</button></div>}
    <section className="metrics">
      <article><span>Thiết bị</span><strong>{devices.length}</strong></article>
      <article><span>Quản trị viên hiển thị</span><strong>{admins.length || "—"}</strong></article>
      <article><span>Sự kiện nhật ký</span><strong>{audit.length}</strong></article>
      <article><span>Phiên màn hình đang hoạt động</span><strong>{screenSessions.filter(item => item.state === "active").length}</strong></article>
    </section>


    <section className="panel">
      <div className="panel-head"><div><h2>Xác thực đa yếu tố (MFA)</h2><p>Khuyến nghị bật TOTP cho tài khoản quản trị.</p></div><span className={identity.mfa_enabled ? "status active" : "status"}>{identity.mfa_enabled ? "Đã bật" : "Chưa bật"}</span></div>
      {!identity.mfa_enabled && !mfaSecret && <button onClick={beginMfa}>Bắt đầu bật MFA</button>}
      {mfaSecret && <div className="invite"><strong>Thêm secret vào ứng dụng Authenticator, sau đó nhập mã 6 số.</strong><code>{mfaSecret}</code><code>{mfaUri}</code><label>Mã xác thực<input inputMode="numeric" maxLength={6} value={mfaCode} onChange={e => setMfaCode(e.target.value)} /></label><button onClick={confirmMfa}>Xác nhận và bật MFA</button></div>}
      {identity.mfa_enabled && <div className="admin-form"><label>Mật khẩu hiện tại<input type="password" value={disablePassword} onChange={e => setDisablePassword(e.target.value)} /></label><label>Mã Authenticator<input inputMode="numeric" maxLength={6} value={disableCode} onChange={e => setDisableCode(e.target.value)} /></label><button className="danger" onClick={disableMfa}>Tắt MFA</button></div>}
      <small>Giữ bí mật secret Authenticator. Owner có thể reset MFA cho tài khoản quản trị khác nếu người dùng mất thiết bị xác thực.</small>
    </section>


    <section className="panel">
      <div className="panel-head"><div><h2>Luật DNS Firewall</h2><p>Luật tên miền đồng bộ tới Android khi bật DNS Firewall; không chặn DoH/DoT hoặc toàn bộ lưu lượng IP.</p></div><button className="secondary" onClick={() => refresh(token)}>Làm mới</button></div>
      {canManageFirewall && <form className="admin-form" onSubmit={createFirewallRule}>
        <label>Tên miền<input value={ruleDomain} onChange={e => setRuleDomain(e.target.value)} placeholder="phishing.example" required /></label>
        <label>Nhóm<select value={ruleCategory} onChange={e => setRuleCategory(e.target.value)}><option value="manual">Thủ công</option><option value="malware">Malware</option><option value="phishing">Phishing</option><option value="tracking">Tracking</option></select></label>
        <label>Ghi chú<input value={ruleNote} onChange={e => setRuleNote(e.target.value)} maxLength={240} /></label>
        <button disabled={busy}>Thêm luật chặn</button>
      </form>}
      <div className="table-wrap"><table><thead><tr><th>Tên miền</th><th>Nhóm</th><th>Ghi chú</th><th>Trạng thái</th><th></th></tr></thead><tbody>
        {firewallRules.map(rule => <tr key={rule.id}><td>{rule.domain}</td><td>{rule.category}</td><td>{rule.note || "—"}</td><td>{rule.enabled ? "Đang bật" : "Tạm tắt"}</td><td>{canManageFirewall && <><button className="secondary" onClick={() => toggleFirewallRule(rule)}>{rule.enabled ? "Tắt" : "Bật"}</button> <button className="danger" onClick={() => deleteFirewallRule(rule)}>Xóa</button></>}</td></tr>)}
        {firewallRules.length === 0 && <tr><td colSpan={5} className="empty">Chưa có luật DNS.</td></tr>}
      </tbody></table></div>
    </section>

    <section className="panel">
      <div className="panel-head"><div><h2>Thiết bị đã đăng ký</h2><p>Thông tin trạng thái và lần kết nối gần nhất.</p></div><button className="secondary" onClick={() => refresh(token)}>Làm mới</button></div>
      {canInvite && <div className="inline-action"><button onClick={createInvite} disabled={busy}>Tạo mã đăng ký thiết bị</button>
        {invite && <div className="invite"><strong>Mã chỉ hiển thị một lần · hết hạn {new Date(invite.expires_at).toLocaleTimeString()}</strong><code>{invite.enrollment_token}</code><button className="secondary" onClick={() => navigator.clipboard.writeText(invite.enrollment_token)}>Sao chép mã</button></div>}
      </div>}
      <div className="table-wrap"><table><thead><tr><th>Tên thiết bị</th><th>Nền tảng</th><th>Phiên bản</th><th>Trạng thái</th><th>Lần cuối</th><th>Quét</th><th></th></tr></thead>
        <tbody>{devices.map(device => <tr key={device.id}><td>{device.display_name}</td><td>{device.platform}</td><td>{device.app_version || "—"}</td><td><span className={device.status === "active" ? "status active" : "status"}>{device.status}</span></td><td>{device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : "Chưa kết nối"}</td><td><button className="secondary" onClick={() => viewScans(device)}>Xem</button></td><td>{canRevoke && device.status === "active" && <button className="danger" onClick={() => revokeDevice(device.id)}>Thu hồi</button>}</td></tr>)}
        {devices.length === 0 && <tr><td colSpan={7} className="empty">Chưa có thiết bị.</td></tr>}</tbody>
      </table></div>

      {scanDevice && <div className="scan-results">
        <div className="panel-head"><div><h2>Kết quả Deep Scan · {scanDevice}</h2><p>Chỉ là kết quả kiểm tra tĩnh/heuristic, không phải xác nhận virus.</p></div><button className="secondary" onClick={() => { setScanDevice(null); setScanRows([]); }}>Đóng</button></div>
        {scanRows.length === 0 ? <p>Thiết bị chưa gửi kết quả quét.</p> : scanRows.map(row => <div className="scan-row" key={row.id}>
          <strong>{row.scan_type} · {new Date(row.completed_at).toLocaleString()}</strong>
          <span>Đã kiểm tra: {row.summary.scanned} · Nguy cơ cao: {row.summary.high_risk} · Vừa: {row.summary.medium_risk} · Một phần: {row.summary.partial}</span>
          <small>Engine {row.engine_version} · {row.definition_version}</small>
        </div>)}
      </div>}
    </section>

    {isOwner && <section className="panel">
      <div className="panel-head"><div><h2>Multi Admin</h2><p>Chỉ Owner được tạo hoặc quản lý tài khoản quản trị.</p></div></div>
      <form className="admin-form" onSubmit={createAdmin}>
        <label>Email<input type="email" value={newAdminEmail} onChange={e => setNewAdminEmail(e.target.value)} required /></label>
        <label>Mật khẩu (tối thiểu 12 ký tự)<input type="password" minLength={12} value={newAdminPassword} onChange={e => setNewAdminPassword(e.target.value)} required /></label>
        <label>Vai trò<select value={newAdminRole} onChange={e => setNewAdminRole(e.target.value)}><option value="super_admin">Super Admin</option><option value="security_admin">Security Admin</option><option value="viewer">Viewer</option></select></label>
        <button disabled={busy}>Tạo tài khoản</button>
      </form>
      <div className="table-wrap"><table><thead><tr><th>Email</th><th>Vai trò</th><th>Trạng thái</th><th>MFA</th><th></th></tr></thead><tbody>{admins.map(item => <tr key={item.id}><td>{item.email}</td><td>{item.role}</td><td>{item.active}</td><td>{item.mfa_enabled}</td><td>{item.mfa_enabled === "true" && item.id !== identity.id && <button className="danger" onClick={() => resetAdminMfa(item.id)}>Reset MFA</button>}</td></tr>)}</tbody></table></div>
    </section>}



    <section className="panel">
      <div className="panel-head"><div><h2>Phiên chia sẻ màn hình</h2><p>Yêu cầu chỉ được tạo khi thiết bị đã tự cấp consent OS. Người dùng thiết bị phải chấp nhận trên máy. Video/WebRTC chưa được kết nối.</p></div><button className="secondary" onClick={() => refresh(token)}>Làm mới</button></div>
      {canRequestScreen && <div className="admin-form">
        <label>Thiết bị đã đăng ký<select value={screenDeviceId} onChange={e => setScreenDeviceId(e.target.value)}>
          <option value="">Chọn thiết bị</option>
          {devices.filter(device => device.status === "active").map(device => <option key={device.id} value={device.id}>{device.display_name} · {device.platform}</option>)}
        </select></label>
        <button disabled={busy || !screenDeviceId} onClick={requestScreenSession}>Gửi yêu cầu xem màn hình</button>
      </div>}
      <div className="table-wrap"><table><thead><tr><th>Thiết bị</th><th>Trạng thái</th><th>Yêu cầu lúc</th><th>Bắt đầu</th><th>Kết thúc</th><th></th></tr></thead><tbody>
        {screenSessions.map(item => <tr key={item.session_id}><td>{item.device_name}</td><td>{item.state}</td><td>{new Date(item.created_at).toLocaleString()}</td><td>{item.started_at ? new Date(item.started_at).toLocaleString() : "—"}</td><td>{item.ended_at ? new Date(item.ended_at).toLocaleString() : "—"}</td><td>{["requested", "active"].includes(item.state) && canRequestScreen && <button className="danger" disabled={busy} onClick={() => endScreenSession(item.session_id)}>Kết thúc</button>}</td></tr>)}
        {screenSessions.length === 0 && <tr><td colSpan={6} className="empty">Chưa có phiên.</td></tr>}
      </tbody></table></div>
    </section>

    <section className="panel">
      <div className="panel-head"><div><h2>Nhật ký bảo mật</h2><p>Sự kiện quản trị và đăng ký thiết bị.</p></div></div>
      <div className="table-wrap"><table><thead><tr><th>Thời gian</th><th>Sự kiện</th><th>Kết quả</th><th>Admin</th></tr></thead><tbody>{audit.map(event => <tr key={event.id}><td>{new Date(event.created_at).toLocaleString()}</td><td>{event.event_type}</td><td>{event.outcome}</td><td>{event.actor_admin_id ?? "Hệ thống"}</td></tr>)}
        {audit.length === 0 && <tr><td colSpan={4} className="empty">Chưa có sự kiện.</td></tr>}</tbody></table></div>
    </section>
    <footer>HRB Firewall · Screen streaming and live remote view are not enabled in this build.</footer>
  </main>;
}
