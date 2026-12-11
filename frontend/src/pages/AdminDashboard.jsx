import { useState, useEffect } from "react";
import axiosClient from "../api/axiosClient";

export default function AdminDashboard() {
  const [trains, setTrains] = useState([]);
  const [newTrain, setNewTrain] = useState({
    train_number: "",
    name: "",
    base_fare_per_km: 0.70,
    src_code: "SBC",
    dep_time: "08:00",
    dst_code: "MAS",
    arr_time: "14:00",
    distance_km: 362,
  });
  const [cancelDate, setCancelDate] = useState(new Date().toISOString().split("T")[0]);
  const [error, setError] = useState("");

  const loadTrains = async () => {
    setError("");
    try {
      const { data } = await axiosClient.get("/admin/trains");
      setTrains(data);
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to load trains");
    }
  };

  useEffect(() => {
    loadTrains();
  }, []);

  const handleAddTrain = async (e) => {
    e.preventDefault();
    try {
      await axiosClient.post("/admin/trains", {
        train_number: newTrain.train_number,
        name: newTrain.name,
        base_fare_per_km: Number(newTrain.base_fare_per_km),
        stops: [
          { station_code: newTrain.src_code, departure_time: newTrain.dep_time, distance_from_source_km: 0, day_offset: 0 },
          { station_code: newTrain.dst_code, arrival_time: newTrain.arr_time, distance_from_source_km: Number(newTrain.distance_km), day_offset: 0 },
        ],
      });
      alert("Train added with 30-day schedule!");
      setNewTrain({ ...newTrain, train_number: "", name: "" });
      loadTrains();
    } catch (err) {
      alert(err.response?.data?.detail || "Error adding train");
    }
  };

  const handleUpdateFare = async (trainId, currentFare) => {
    const updated = prompt("Enter new base fare per km (₹):", currentFare);
    if (!updated || isNaN(updated) || Number(updated) <= 0) return;
    try {
      await axiosClient.patch(`/admin/trains/${trainId}/fare`, { base_fare_per_km: Number(updated) });
      loadTrains();
    } catch (err) {
      alert(err.response?.data?.detail || "Error updating fare");
    }
  };

  const handleCancelRun = async (trainId) => {
    if (!window.confirm(`Cancel all runs and PNRs for this train on ${cancelDate}?`)) return;
    try {
      const { data } = await axiosClient.delete(`/admin/trains/${trainId}/schedule/${cancelDate}`);
      alert(data.message);
    } catch (err) {
      alert(err.response?.data?.detail || "Error cancelling train run");
    }
  };

  return (
    <div style={{ maxWidth: "960px", margin: "20px auto", padding: "0 16px" }}>
      <h2>🛠️ Railway Admin Control Panel</h2>
      {error && <div style={{ background: "#ffe5e5", color: "#c00", padding: "10px", borderRadius: "6px", marginBottom: "14px" }}>{error}</div>}

      {/* Add Train Form */}
      <form onSubmit={handleAddTrain} style={styles.card}>
        <h4 style={{ marginTop: 0 }}>+ Add New Express Train</h4>
        <div style={styles.grid}>
          <input placeholder="Train No (e.g. 12609)" required value={newTrain.train_number} onChange={(e) => setNewTrain({ ...newTrain, train_number: e.target.value })} style={styles.input} />
          <input placeholder="Train Name" required value={newTrain.name} onChange={(e) => setNewTrain({ ...newTrain, name: e.target.value })} style={styles.input} />
          <input type="number" step="0.05" placeholder="Fare/km" required value={newTrain.base_fare_per_km} onChange={(e) => setNewTrain({ ...newTrain, base_fare_per_km: e.target.value })} style={styles.input} />
          <input placeholder="Source Code (SBC)" required value={newTrain.src_code} onChange={(e) => setNewTrain({ ...newTrain, src_code: e.target.value })} style={styles.input} />
          <input type="time" required value={newTrain.dep_time} onChange={(e) => setNewTrain({ ...newTrain, dep_time: e.target.value })} style={styles.input} />
          <input placeholder="Dest Code (MAS)" required value={newTrain.dst_code} onChange={(e) => setNewTrain({ ...newTrain, dst_code: e.target.value })} style={styles.input} />
          <input type="time" required value={newTrain.arr_time} onChange={(e) => setNewTrain({ ...newTrain, arr_time: e.target.value })} style={styles.input} />
          <input type="number" placeholder="Distance (km)" required value={newTrain.distance_km} onChange={(e) => setNewTrain({ ...newTrain, distance_km: e.target.value })} style={styles.input} />
        </div>
        <button type="submit" style={styles.primaryBtn}>Create Train & 30-Day Inventory</button>
      </form>

      {/* Manage Existing Trains */}
      <div style={styles.card}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "12px" }}>
          <h4 style={{ margin: 0 }}>Active Trains & Schedule Control</h4>
          <div>
            <label style={{ fontSize: "13px", marginRight: "8px" }}>Target Cancel Date:</label>
            <input type="date" value={cancelDate} onChange={(e) => setCancelDate(e.target.value)} style={styles.input} />
          </div>
        </div>

        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "14px" }}>
          <thead>
            <tr style={{ background: "#f1f5f9", textAlign: "left" }}>
              <th style={{ padding: "8px" }}>Train No</th>
              <th style={{ padding: "8px" }}>Name</th>
              <th style={{ padding: "8px" }}>Base Fare/km</th>
              <th style={{ padding: "8px" }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {trains.map((t) => (
              <tr key={t.id} style={{ borderBottom: "1px solid #eee" }}>
                <td style={{ padding: "8px", fontWeight: "bold" }}>{t.train_number}</td>
                <td style={{ padding: "8px" }}>{t.name}</td>
                <td style={{ padding: "8px" }}>₹{t.base_fare_per_km}</td>
                <td style={{ padding: "8px", display: "flex", gap: "8px" }}>
                  <button onClick={() => handleUpdateFare(t.id, t.base_fare_per_km)} style={styles.smallBtn}>
                    Edit Fare
                  </button>
                  <button onClick={() => handleCancelRun(t.id)} style={styles.dangerBtn}>
                    Cancel Date Run
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const styles = {
  card: { background: "#fff", padding: "18px", borderRadius: "10px", border: "1px solid #ddd", marginBottom: "20px" },
  grid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: "10px", marginBottom: "12px" },
  input: { padding: "8px", borderRadius: "5px", border: "1px solid #ccc", fontSize: "13px" },
  primaryBtn: { background: "#213d77", color: "#fff", border: "none", padding: "10px 18px", borderRadius: "6px", fontWeight: "bold", cursor: "pointer" },
  smallBtn: { background: "#eef2f7", border: "1px solid #213d77", color: "#213d77", padding: "5px 10px", borderRadius: "4px", cursor: "pointer", fontSize: "12px" },
  dangerBtn: { background: "#dc3545", border: "none", color: "#fff", padding: "5px 10px", borderRadius: "4px", cursor: "pointer", fontSize: "12px" },
};
