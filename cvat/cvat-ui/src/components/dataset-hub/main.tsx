import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ConfigProvider } from "antd";
import "./styles/theme.css";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider theme={{ token: { colorPrimary: "#d80030", borderRadius: 6, fontFamily: '"Be Vietnam Pro", Inter, ui-sans-serif, system-ui, sans-serif' } }}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
    </ConfigProvider>
  </React.StrictMode>,
);
