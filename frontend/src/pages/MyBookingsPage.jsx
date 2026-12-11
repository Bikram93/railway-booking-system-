import { useState, useEffect } from "react";
import axiosClient from "../api/axiosClient";

export default function MyBookingsPage() {
  const [bookings, setBookings] = useState([]);
  const [selectedPax, setSelectedPax] = useState({}); // { [pnr]: [paxId1, paxId2] }
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const fetchBookings = async () => {
    setLoading(true);
    setError("");
    try {
      const { data } = await axiosClient.get("/bookings/my-bookings");
      setBookings(data);
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to load your bookings");
    } finally {
      setLoading(false);
    }
  };

  const statusColor = (status) => {
    if (status === "CONFIRMED") return "#28a745";
    if (status === "RAC" || status === "PENDING_PAYMENT") return "#d97706";
    if (status === "WAITLIST") return "#e05d00";
    return "#dc3545";
  };

  useEffect(() => {
    fetchBookings();
  }, []);

  const togglePassenger = (pnr, paxId) => {
    const current = selectedPax[pnr] || [];
    const updated = current.includes(paxId)
      ? current.filter((id) => id !== paxId)
      : [...current, paxId];
    setSelectedPax({ ...selectedPax, [pnr]: updated });
  };

  const handleCancel = async (pnr, cancelAll = false) => {
    const ids = cancelAll ? null : selectedPax[pnr];
    if (!cancelAll && (!ids || ids.length === 0)) {
      alert("Select at least one passenger checkbox to cancel, or click 'Cancel Full Ticket'.");
      return;
    }
    if (!window.confirm("Confirm ticket cancellation? Freed seats will immediately auto-upgrade RAC/WL passengers.")) {
      return;
    }
    try {
      await axiosClient.post(`/bookings/${pnr}/cancel`, { passenger_ids: ids });
      setSelectedPax({ ...selectedPax, [pnr]: [] });
      fetchBookings();
    } catch (err) {
      alert(err.response?.data?.detail || "Cancellation failed");
    }
  };

  if (loading) return <p style={{ textAlign: "center" }}>Loading your bookings...</p>;

  return (
    <div style={{ maxWidth: "900px", margin: "20px auto", padding: "0 16px" }}>
      <h3>🎫 My Booked Tickets</h3>
      {error && <p style={{ color: "#c00", background: "#ffe5e5", padding: "10px", borderRadius: "6px" }}>{error}</p>}
      {!error && bookings.length === 0 && <p>You have no bookings yet.</p>}

      {bookings.map((b) => {
        const isCancellable = !["CANCELLED", "EXPIRED"].includes(b.status);
        return (
          <div key={b.id} style={styles.card}>
            <div style={styles.header}>
              <div>
                <strong>PNR: {b.pnr}</strong> • Journey Date: <strong>{b.travel_date}</strong> • Class: {b.coach_class}
              </div>
              <span style={{ ...styles.badge, background: statusColor(b.status) }}>
                {b.status}
              </span>
            </div>

            <table style={{ width: "100%", fontSize: "13px", marginTop: "10px", borderCollapse: "collapse" }}>
              <thead>
                <tr style={{ background: "#f1f5f9", textAlign: "left" }}>
                  {isCancellable && <th style={{ padding: "6px", width: "30px" }}>Select</th>}
                  <th style={{ padding: "6px" }}>Passenger</th>
                  <th style={{ padding: "6px" }}>Age/Gender</th>
                  <th style={{ padding: "6px" }}>Live Status</th>
                </tr>
              </thead>
              <tbody>
                {b.passengers.map((p) => {
                  const canCancelPax = isCancellable && p.current_status !== "CAN";
                  return (
                    <tr key={p.id} style={{ borderBottom: "1px solid #eee" }}>
                      {isCancellable && (
                        <td style={{ padding: "6px" }}>
                          {canCancelPax && (
                            <input
                              type="checkbox"
                              checked={(selectedPax[b.pnr] || []).includes(p.id)}
                              onChange={() => togglePassenger(b.pnr, p.id)}
                            />
                          )}
                        </td>
                      )}
                      <td style={{ padding: "6px" }}>{p.name}</td>
                      <td style={{ padding: "6px" }}>{p.age}/{p.gender}</td>
                      <td style={{ padding: "6px", fontWeight: "bold", color: p.current_status === "CAN" ? "#c00" : "#155724" }}>
                        {p.current_status}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {isCancellable && (
              <div style={{ display: "flex", gap: "10px", justifyContent: "flex-end", marginTop: "12px" }}>
                <button onClick={() => handleCancel(b.pnr, false)} style={styles.outlineBtn}>
                  Cancel Selected Passengers
                </button>
                <button onClick={() => handleCancel(b.pnr, true)} style={styles.dangerBtn}>
                  Cancel Full Ticket
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

const styles = {
  card: { background: "#fff", padding: "16px", borderRadius: "8px", border: "1px solid #ddd", marginBottom: "14px" },
  header: { display: "flex", justifyContent: "space-between", alignItems: "center" },
  badge: { color: "#fff", padding: "3px 10px", borderRadius: "12px", fontSize: "12px", fontWeight: "bold" },
  outlineBtn: { background: "#fff", border: "1px solid #dc3545", color: "#dc3545", padding: "6px 12px", borderRadius: "5px", cursor: "pointer", fontSize: "13px" },
  dangerBtn: { background: "#dc3545", border: "none", color: "#fff", padding: "6px 12px", borderRadius: "5px", cursor: "pointer", fontSize: "13px", fontWeight: "bold" },
};
