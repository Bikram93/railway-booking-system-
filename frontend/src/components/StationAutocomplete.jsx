import { useState, useEffect, useRef } from "react";
import axiosClient from "../api/axiosClient";

export default function StationAutocomplete({ label, value, onSelect, placeholder }) {
  const [query, setQuery] = useState(value ? `${value.code} - ${value.name}` : "");
  const [suggestions, setSuggestions] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const wrapperRef = useRef(null);

  useEffect(() => {
    setQuery(value ? `${value.code} - ${value.name}` : "");
  }, [value]);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleInputChange = async (e) => {
    const text = e.target.value;
    setQuery(text);
    setIsOpen(true);
    try {
      const { data } = await axiosClient.get("/trains/stations", { params: { q: text } });
      setSuggestions(data);
    } catch {
      setSuggestions([]);
    }
  };

  const handleFocus = async () => {
    setIsOpen(true);
    if (suggestions.length === 0) {
      try {
        const { data } = await axiosClient.get("/trains/stations", { params: { q: "" } });
        setSuggestions(data);
      } catch {
        setSuggestions([]);
      }
    }
  };

  return (
    <div ref={wrapperRef} style={{ position: "relative", flex: 1 }}>
      <label style={styles.label}>{label}</label>
      <input
        type="text"
        value={query}
        onFocus={handleFocus}
        onChange={handleInputChange}
        placeholder={placeholder}
        style={styles.input}
      />
      {isOpen && suggestions.length > 0 && (
        <ul style={styles.dropdown}>
          {suggestions.map((st) => (
            <li
              key={st.id}
              onClick={() => {
                onSelect(st);
                setQuery(`${st.code} - ${st.name}`);
                setIsOpen(false);
              }}
              style={styles.item}
            >
              <strong>{st.code}</strong> — {st.name} <span style={styles.city}>({st.city})</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const styles = {
  label: { display: "block", fontSize: "12px", fontWeight: "bold", color: "#444", marginBottom: "4px" },
  input: { width: "100%", padding: "10px", borderRadius: "6px", border: "1px solid #ccc", fontSize: "14px", boxSizing: "border-box" },
  dropdown: {
    position: "absolute", top: "100%", left: 0, right: 0, background: "#fff",
    border: "1px solid #ddd", borderRadius: "6px", maxHeight: "220px", overflowY: "auto",
    margin: "4px 0 0", padding: 0, listStyle: "none", zIndex: 50, boxShadow: "0 6px 16px rgba(0,0,0,0.12)",
  },
  item: { padding: "10px 12px", cursor: "pointer", borderBottom: "1px solid #f2f2f2", fontSize: "13px" },
  city: { color: "#777", fontSize: "12px" },
};
