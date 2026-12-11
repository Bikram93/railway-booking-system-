import { useState } from "react";
import axiosClient from "../api/axiosClient";

export default function PnrEnquiryWidget() {
  const [pnr, setPnr] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleCheckPnr = async (e) => {
    e.preventDefault();
    if (pnr.trim().length !== 10) {
      setError("Please enter a valid 10-digit PNR number.");
      return;
    }
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const { data } = await axiosClient.get(`/bookings/pnr/${pnr.trim()}`);
      setResult(data);
    } catch (err) {
      setError(err.response?.data?.detail || "PNR not found");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={styles.card}>
      <h4 style={{ margin: "0 0 10px", color: "#213d77" }}>🔍 Live PNR Status Enquiry</h4>
      <form onSubmit={handleCheckPnr} style={{ display: "flex", gap: "8px" }}>
        <input
          type="text"
          maxLength={10}
          placeholder="Enter 10-digit PNR (e.g. 8492017462)"
          value={pnr}
          onChange={(e) => setPnr(e.target.value.replace(/\D/g, ""))}
          style={styles.input}
        />
        <button type="submit" disabled={loading} style={styles.btn}>
          {loading ? "Checking..." : "Check Status"}
        </button>
      </form>

      {error && <p style={{ color: "#c00", fontSize: "13px", marginTop: "8px" }}>{error}</p>}

      {result && (
        <div style={styles.resultBox}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "8px" }}>
            <span>
              PNR: <strong>{result.pnr}</strong> | Class: <strong>{result.coach_class}</strong> | Date: <strong>{result.travel_date}</strong>
            </span>
            <span style={styles.badge}>{result.status}</span>
          </div>
          <table style={{ width: "100%", fontSize: "13px", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ background: "#e2e8f0", textAlign: "left" }}>
                <th style={{ padding: "6px" }}>Passenger</th>
                <th style={{ padding: "6px" }}>Age/Sex</th>
                <th style={{ padding: "6px" }}>Current Status / Berth</th>
              </tr>
            </thead>
            <tbody>
              {result.passengers.map((p) => (
                <tr key={p.id} style={{ borderBottom: "1px solid #ddd" }}>
                  <td style={{ padding: "6px" }}>{p.name}</td>
                  <td style={{ padding: "6px" }}>{p.age}/{p.gender}</td>
                  <td style={{ padding: "6px", fontWeight: "bold" }}>{p.current_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const styles = {
  card: { background: "#fff", padding: "18px", borderRadius: "10px", boxShadow: "0 2px 10px rgba(0,0,0,0.06)", marginBottom: "20px" },
  input: { flex: 1, padding: "9px 12px", borderRadius: "6px", border: "1px solid #ccc", fontSize: "14px" },
  btn: { background: "#213d77", color: "#fff", border: "none", padding: "9px 18px", borderRadius: "6px", fontWeight: "bold", cursor: "pointer" },
  resultBox: { marginTop: "14px", padding: "12px", background: "#f8fafc", borderRadius: "8px", border: "1px solid #cbd5e1" },
  badge: { background: "#213d77", color: "#fff", padding: "2px 10px", borderRadius: "12px", fontSize: "12px", fontWeight: "bold" },
};
