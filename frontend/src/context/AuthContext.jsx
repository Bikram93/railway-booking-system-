import { createContext, useContext, useState, useEffect } from "react";
import axiosClient from "../api/axiosClient";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(() => {
    const saved = sessionStorage.getItem("rail_user");
    return saved ? JSON.parse(saved) : null;
  });
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);

  useEffect(() => {
    const handleForceLogout = () => setUser(null);
    window.addEventListener("auth:logout", handleForceLogout);
    return () => window.removeEventListener("auth:logout", handleForceLogout);
  }, []);

  const saveSession = (token, userData) => {
    sessionStorage.setItem("rail_token", token);
    sessionStorage.setItem("rail_user", JSON.stringify(userData));
    setUser(userData);
    setIsAuthModalOpen(false);
  };

  const login = async (email, password) => {
    const { data } = await axiosClient.post("/auth/login", { email, password });
    saveSession(data.access_token, data.user);
  };

  const register = async (full_name, email, password) => {
    const { data } = await axiosClient.post("/auth/register", {
      full_name,
      email,
      password,
    });
    saveSession(data.access_token, data.user);
  };

  const logout = () => {
    sessionStorage.removeItem("rail_token");
    sessionStorage.removeItem("rail_user");
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        isAdmin: Boolean(user?.is_admin),
        isAuthModalOpen,
        openAuthModal: () => setIsAuthModalOpen(true),
        closeAuthModal: () => setIsAuthModalOpen(false),
        login,
        register,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
