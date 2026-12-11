import { useState } from "react";
import axiosClient from "../api/axiosClient";
import StationAutocomplete from "../components/StationAutocomplete";

export default function TrainSearchPage({ onSelectBooking }) {
  const todayStr = new Date().toISOString().split("T")[0];
  const [source, setSource] = useState({ code: "SBC", name: "KSR Bengaluru City Jn", city: "Bengaluru" });
  const [destination, setDestination] = useState({ code: "NDLS", name: "New Delhi", city: "New Delhi" });
  const [travelDate, setTravelDate] = useState(todayStr);
  const [classFilter, setClassFilter] = useState("ALL");
  const [trains, setTrains] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [searched, setSearched] = useState(false);

  const handleSwap = () => {
    setSource(destination);
    setDestination(source);
  };

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!source || !destination) return;
    setLoading(true);
    setError("");
    setSearched(true);
    try {
      const { data } = await axiosClient.get("/trains/search", {
        params: {
          source: source.code,
          destination: destination.code,
          travel_date: travelDate,
        },
      });
      setTrains(data);
    } catch (err) {
      setError(err.response?.data?.detail || "Failed to search trains");
      setTrains([]);
    } finally {
      setLoading(false);
    }
  };

  const getBadgeStyle = (type) => {
    switch (type) {
      case "AVAILABLE":
        return { background: "#e6f7ed", border: "1px solid #28a745", color: "#155724" };
      case "RAC":
        return { background: "#fff8e6", border: "1px solid #f0ad4e", color: "#856404" };
      case "WAITLIST":
        return { background: "#ffeaea", border: "1px solid #dc3545", color: "#721c24" };
      default:
        return { background: "#f1f1f1", border: "1px solid #999", color: "#555" };
    }
  };

  return (
    <div style={{ maxWidth: "960px", margin: "24px auto", padding: "0 16px" }}>
      {/* Search Bar */}
      <form onSubmit={handleSearch} style={styles.searchCard}>
        <StationAutocomplete
          label="FROM"
          value={source}
          onSelect={setSource}
          placeholder="Origin station (e.g., SBC)"
        />
        <button type="button" onClick={handleSwap} style={styles.swapBtn} title="Swap Stations">
          ⇄
        </button>
        <StationAutocomplete
          label="TO"
          value={destination}
          onSelect={setDestination}
          placeholder="Destination station (e.g., NDLS)"
        />
        <div>
          <label style={styles.label}>JOURNEY DATE</label>
          <input
            type="date"
            value={travelDate}
            min={todayStr}
            onChange={(e) => setTravelDate(e.target.value)}
            style={styles.dateInput}
            required
          />
        </div>
        <button type="submit" disabled={loading} style={styles.searchBtn}>
          {loading ? "Searching..." : "Search Trains"}
        </button>
      </form>

      {/* Class Filter Tabs */}
      <div style={styles.filterTabs}>
        {["ALL", "SL", "3A", "2A"].map((cls) => (
          <button
            key={cls}
            onClick={() => setClassFilter(cls)}
            style={{
              ...styles.tabBtn,
              ...(classFilter === cls ? styles.activeTab : {}),
            }}
          >
            {cls === "ALL" ? "All Classes" : cls}
          </button>
        ))}
      </div>

      {error && <div style={styles.errorBox}>{error}</div>}

      {/* Train Results */}
      {searched && !loading && trains.length === 0 && !error && (
        <div style={styles.emptyBox}>No direct trains found for this route and date.</div>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
        {trains.map((train) => {
          const visibleClasses =
            classFilter === "ALL"
              ? train.classes
              : train.classes.filter((c) => c.coach_class === classFilter);

          if (visibleClasses.length === 0) return null;

          return (
            <div key={train.train_id} style={styles.trainCard}>
              <div style={styles.trainHeader}>
                <div>
                  <span style={styles.trainNum}>{train.train_number}</span>
                  <strong style={{ fontSize: "17px", marginLeft: "8px" }}>{train.train_name}</strong>
                </div>
                <span style={{ fontSize: "13px", color: "#555" }}>
                  {train.distance_km} km • {train.duration_days > 0 ? `+${train.duration_days} Day(s)` : "Same Day"}
                </span>
              </div>

              <div style={styles.timingRow}>
                <div>
                  <strong>{train.departure_time?.slice(0, 5) || "--:--"}</strong>
                  <div style={styles.stationSub}>{train.source_code} ({train.source_name})</div>
                </div>
                <div style={styles.routeLine}>────────── 🚆 ──────────</div>
                <div style={{ textAlign: "right" }}>
                  <strong>{train.arrival_time?.slice(0, 5) || "--:--"}</strong>
                  <div style={styles.stationSub}>{train.dest_code} ({train.dest_name})</div>
                </div>
              </div>

              {/* Class Availability Cards */}
              <div style={styles.classGrid}>
                {visibleClasses.map((cls) => {
                  const badge = getBadgeStyle(cls.availability_type);
                  const disabled = cls.availability_type === "REGRET";

                  return (
                    <div
                      key={cls.coach_class}
                      onClick={() =>
                        !disabled &&
                        onSelectBooking?.({ train, selectedClass: cls, travelDate })
                      }
                      style={{
                        ...styles.classCard,
                        ...badge,
                        opacity: disabled ? 0.6 : 1,
                        cursor: disabled ? "not-allowed" : "pointer",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", fontWeight: "bold" }}>
                        <span>{cls.coach_class}</span>
                        <span>₹{cls.fare}</span>
                      </div>
                      <div style={{ marginTop: "6px", fontWeight: "bold", fontSize: "14px" }}>
                        {cls.status_label}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const styles = {
  searchCard: {
    display: "flex", flexWrap: "wrap", gap: "12px", alignItems: "flex-end",
    background: "#fff", padding: "20px", borderRadius: "10px", boxShadow: "0 4px 14px rgba(0,0,0,0.08)",
  },
  label: { display: "block", fontSize: "12px", fontWeight: "bold", color: "#444", marginBottom: "4px" },
  dateInput: { padding: "9px 10px", borderRadius: "6px", border: "1px solid #ccc", fontSize: "14px" },
  swapBtn: {
    padding: "9px 12px", borderRadius: "50%", border: "1px solid #ccc",
    background: "#f8f9fa", cursor: "pointer", fontWeight: "bold",
  },
  searchBtn: {
    padding: "10px 20px", background: "#fb792b", color: "#fff", border: "none",
    borderRadius: "6px", fontWeight: "bold", cursor: "pointer", fontSize: "14px",
  },
  filterTabs: { display: "flex", gap: "8px", margin: "16px 0" },
  tabBtn: {
    padding: "6px 14px", borderRadius: "20px", border: "1px solid #ccc",
    background: "#fff", cursor: "pointer", fontSize: "13px",
  },
  activeTab: { background: "#213d77", color: "#fff", borderColor: "#213d77" },
  trainCard: {
    background: "#fff", padding: "18px", borderRadius: "10px",
    border: "1px solid #e2e8f0", boxShadow: "0 2px 8px rgba(0,0,0,0.04)",
  },
  trainHeader: { display: "flex", justifyContent: "space-between", alignItems: "center", borderBottom: "1px solid #eee", paddingBottom: "10px" },
  trainNum: { background: "#213d77", color: "#fff", padding: "2px 8px", borderRadius: "4px", fontSize: "13px", fontWeight: "bold" },
  timingRow: { display: "flex", justifyContent: "space-between", alignItems: "center", margin: "14px 0" },
  stationSub: { fontSize: "12px", color: "#666" },
  routeLine: { color: "#999", fontSize: "13px" },
  classGrid: { display: "flex", gap: "12px", flexWrap: "wrap" },
  classCard: { minWidth: "130px", padding: "10px 14px", borderRadius: "8px", transition: "transform 0.1s" },
  errorBox: { background: "#ffe5e5", color: "#c00", padding: "12px", borderRadius: "6px", marginBottom: "12px" },
  emptyBox: { background: "#fff", padding: "24px", textAlign: "center", borderRadius: "8px", color: "#666" },
};
