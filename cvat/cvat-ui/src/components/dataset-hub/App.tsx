import { Route, Switch } from "react-router-dom";
import { ConfigProvider } from "antd";
import PartnerManagementPage from "./pages/PartnerManagementPage";
import AcceptancePage from "./pages/AcceptancePage";
import "./styles/theme.css";
import "./index.css";
import ApiKeyGate from "./components/ApiKeyGate";
import { ToastProvider } from "./components/ui/toast";
import AdminUsersPage from "./pages/AdminUsersPage";
import AuditLogPage from "./pages/AuditLogPage";
import DataDictionaryPage from "./pages/DataDictionaryPage";
import DatasetListPage from "./pages/DatasetListPage";
import DatasetDetailPage from "./pages/DatasetDetailPage";
import NewDatasetPage from "./pages/NewDatasetPage";
import TrashPage from "./pages/TrashPage";
import GuideRoadmapPage from "./pages/GuideRoadmapPage";
import TrainingPage from "./pages/TrainingPage";
import InferPage from "./pages/InferPage";
import HubQueryProvider from "./api/HubQueryProvider";

function Page({ children, className }: { children: React.ReactNode; className?: string }): React.JSX.Element {
  return (
    <div className={`hf-scope ${className ?? ""}`}>
      {children}
    </div>
  );
}

export default function App(): React.JSX.Element {
  return (
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: "#e60028",
          colorBgBase: "#fffdf8",
          colorBgLayout: "#f7f3ea",
          colorTextBase: "#1f1e19",
          colorBorder: "rgba(31, 30, 25, 0.16)",
          controlOutline: "transparent",
          fontFamily: '"Be Vietnam Pro", Inter, ui-sans-serif, system-ui, sans-serif',
        },
      }}
    >
      <div className="dataset-hub-page" style={{ height: "100%", overflow: "auto" }}><ToastProvider>
        <HubQueryProvider><ApiKeyGate>
          <Switch>
            <Route exact path="/"><Page className="catalog-page"><DatasetListPage /></Page></Route>
            <Route exact path="/datasets"><Page className="catalog-page"><DatasetListPage /></Page></Route>
            {/* Đặt TRƯỚC route :slug, nếu không "new"/"trash" sẽ bị bắt như một dataset_id */}
            <Route exact path="/datasets/new"><Page className="catalog-page"><NewDatasetPage /></Page></Route>
            <Route exact path="/datasets/trash"><Page className="catalog-page"><TrashPage /></Page></Route>
            {/* Không tự kiểm is_admin ở route này — trang tự gọi GET, backend trả
                403 nếu không phải admin. Link dẫn tới đây chỉ hiện cho admin
                (Header.tsx/DatasetListPage.tsx qua useCurrentUser()), nhưng gõ
                thẳng URL vẫn phải bị chặn đúng ở backend, không phải ở route. */}
            <Route exact path="/admin/partners"><Page className="catalog-page"><PartnerManagementPage /></Page></Route>
            <Route exact path="/acceptance"><Page className="catalog-page"><AcceptancePage /></Page></Route>
            <Route exact path="/admin/users"><Page className="catalog-page"><AdminUsersPage /></Page></Route>
            <Route exact path="/admin/audit"><Page className="catalog-page"><AuditLogPage /></Page></Route>
            <Route exact path="/docs/data-dictionary"><Page className="catalog-page"><DataDictionaryPage /></Page></Route>
            <Route exact path="/docs/guide"><Page className="catalog-page"><GuideRoadmapPage /></Page></Route>
            <Route exact path="/training"><Page className="catalog-page"><TrainingPage /></Page></Route>
            <Route exact path="/infer"><Page className="catalog-page"><InferPage /></Page></Route>
            <Route path="/datasets/:slug"><Page className="detail-page"><DatasetDetailPage /></Page></Route>
          </Switch>
        </ApiKeyGate></HubQueryProvider>
      </ToastProvider></div>
    </ConfigProvider>
  );
}
