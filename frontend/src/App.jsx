import React, { useCallback, useEffect, useMemo, useState } from "react";

const API = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/?$/, "/");

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function Status({ value }) {
  const normalized = (value || "Unknown").toLowerCase();
  return <span className={`status ${normalized}`}>{value || "Unknown"}</span>;
}

export default function App() {
  const [file, setFile] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const refreshJobs = useCallback(async () => {
    if (!API || API.includes("REPLACE_WITH")) {
      setError("Configure VITE_API_BASE_URL in frontend/.env, then rebuild the frontend.");
      return;
    }
    try {
      const response = await fetch(`${API}jobs`);
      if (!response.ok) throw new Error(`Could not load jobs (${response.status})`);
      const data = await response.json();
      setJobs(data.jobs || []);
      if (selected?.job_id) {
        const detailResponse = await fetch(`${API}jobs/${selected.job_id}`);
        const detail = await detailResponse.json();
        if (!detailResponse.ok) throw new Error(detail.error || "Could not refresh job details.");
        setSelected(detail);
      }
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }, [selected]);

  useEffect(() => { refreshJobs(); }, []); // initial load
  useEffect(() => {
    const timer = setInterval(refreshJobs, 4000);
    return () => clearInterval(timer);
  }, [refreshJobs]);

  const stats = useMemo(() => ({
    total: jobs.length,
    completed: jobs.filter((j) => j.status === "Completed").length,
    processing: jobs.filter((j) => ["Pending", "Queued", "Processing"].includes(j.status)).length,
    fraudFlags: jobs.reduce((sum, j) => sum + (Number(j.fraud_count) || 0), 0)
  }), [jobs]);

  async function uploadFile(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    if (!file) return setError("Choose a CSV file first.");
    if (!file.name.toLowerCase().endsWith(".csv")) return setError("Only CSV files are supported.");
    if (file.size > 10 * 1024 * 1024) return setError("The demo upload limit is 10 MB.");
    setBusy(true);
    try {
      const createResponse = await fetch(`${API}upload-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, size: file.size })
      });
      const created = await createResponse.json();
      if (!createResponse.ok) throw new Error(created.error || "Could not create upload.");
      const uploadResponse = await fetch(created.upload_url, {
        method: "PUT",
        headers: { "Content-Type": "text/csv" },
        body: file
      });
      if (!uploadResponse.ok) throw new Error(`S3 upload failed (${uploadResponse.status}).`);
      setMessage(`Uploaded successfully. Job ${created.job_id} has been queued for analysis.`);
      setFile(null);
      document.getElementById("csv-file").value = "";
      await refreshJobs();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function openJob(job) {
    setSelected(job);
    try {
      const response = await fetch(`${API}jobs/${job.job_id}`);
      const data = await response.json();
      if (response.ok) setSelected(data);
      else setError(data.error || "Could not load job.");
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <main className="shell">
      <header className="hero">
        <div className="eyebrow">AWS · MACHINE LEARNING · CLOUD COMPUTING</div>
        <h1>Transaction <span>Fraud</span> Detection</h1>
        <p>Upload a transaction CSV, run a pretrained Random Forest fraud analysis, and inspect the results.</p>
        <div className="hero-note">Demo only: model flags are predictions, not confirmed fraud. Use only compatible anonymized ULB-format data.</div>
      </header>

      <section className="stats">
        <div className="stat"><small>Total jobs</small><strong>{stats.total}</strong></div>
        <div className="stat"><small>Completed</small><strong>{stats.completed}</strong></div>
        <div className="stat"><small>In progress</small><strong>{stats.processing}</strong></div>
        <div className="stat"><small>Potential fraud flags</small><strong>{stats.fraudFlags}</strong></div>
      </section>

      <section className="panel upload-panel">
        <div>
          <div className="eyebrow">NEW ANALYSIS</div>
          <h2>Upload transactions</h2>
          <p className="muted">CSV format · Maximum 10 MB · ULB CSV schema: Time, V1–V28, Amount</p>
        </div>
        <form onSubmit={uploadFile}>
          <label className="file-picker" htmlFor="csv-file">
            <span className="file-icon">↑</span>
            <span>{file ? file.name : "Choose a CSV file"}</span>
            <input id="csv-file" type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </label>
          <button disabled={busy || !file}>{busy ? "Uploading…" : "Upload and analyze"}</button>
        </form>
        {message && <div className="notice success">{message}</div>}
        {error && <div className="notice error">{error}</div>}
      </section>

      <section className="content-grid">
        <section className="panel">
          <div className="section-heading">
            <div><div className="eyebrow">PROCESSING HISTORY</div><h2>Recent jobs</h2></div>
            <button className="secondary" onClick={refreshJobs}>Refresh</button>
          </div>
          {jobs.length === 0 ? (
            <div className="empty">No jobs yet. Upload the sample CSV to run your first analysis.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>File</th><th>Status</th><th>Records</th><th>Fraud flags</th><th></th></tr></thead>
                <tbody>
                  {jobs.map((job) => (
                    <tr key={job.job_id}>
                      <td><strong>{job.filename || job.job_id}</strong><small>{formatDate(job.created_at)}</small></td>
                      <td><Status value={job.status} /></td>
                      <td>{job.total_transactions ?? "—"}</td>
                      <td>{job.fraud_count ?? "—"}</td>
                      <td><button className="text-button" onClick={() => openJob(job)}>Details</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <aside className="panel detail-panel">
          <div className="eyebrow">JOB DETAILS</div>
          <h2>{selected ? (selected.filename || "Selected job") : "Select a job"}</h2>
          {!selected ? <p className="muted">Choose a job from the history to inspect its status and download the results.</p> : (
            <>
              <div className="detail-row"><span>Status</span><Status value={selected.status} /></div>
              <div className="detail-row"><span>Job ID</span><code>{selected.job_id}</code></div>
              <div className="detail-row"><span>Created</span><strong>{formatDate(selected.created_at)}</strong></div>
              <div className="detail-row"><span>Records</span><strong>{selected.total_transactions ?? "—"}</strong></div>
              <div className="detail-row"><span>Potential fraud flags</span><strong>{selected.fraud_count ?? "—"}</strong></div>
              {selected.model_name && <div className="detail-row"><span>Model</span><strong>{selected.model_name}</strong></div>}
              {selected.threshold != null && <div className="detail-row"><span>Threshold</span><strong>{selected.threshold}</strong></div>}
              {selected.error && <div className="notice error">{selected.error}</div>}
              {selected.message && <p className="muted">{selected.message}</p>}
              {selected.download_url && <a className="download" href={selected.download_url}>Download processed CSV ↗</a>}
            </>
          )}
        </aside>
      </section>

      <footer>Built with React, API Gateway, Lambda, S3, DynamoDB, EC2, Systems Manager, Hugging Face, and Terraform.</footer>
    </main>
  );
}
