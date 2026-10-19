import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { ConfigProvider } from "antd";
import App from "./App";
import "./styles/theme.css";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider theme={{
      token: {
        colorPrimary: "#e60028",
        colorBgBase: "#fffdf8",
        colorBgLayout: "#f7f3ea",
        colorTextBase: "#1f1e19",
        colorBorder: "rgba(31, 30, 25, 0.16)",
        borderRadius: 6,
        fontFamily: '"Be Vietnam Pro", Inter, ui-sans-serif, system-ui, sans-serif',
      },
    }}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ConfigProvider>
  </React.StrictMode>,
);
