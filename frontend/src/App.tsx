import { Route, Routes } from "react-router-dom";
import ApiKeyGate from "./components/ApiKeyGate";
import Header from "./components/Header";
import AdminPrelabelConfigPage from "./pages/AdminPrelabelConfigPage";
import AdminUsersPage from "./pages/AdminUsersPage";
import DataDictionaryPage from "./pages/DataDictionaryPage";
import DatasetListPage from "./pages/DatasetListPage";
import DatasetDetailPage from "./pages/DatasetDetailPage";
import NewDatasetPage from "./pages/NewDatasetPage";
import TrashPage from "./pages/TrashPage";

function DetailWithHeader() {
  return (
    <div className="hf-scope detail-page">
      <Header />
      <DatasetDetailPage />
    </div>
  );
}

export default function App() {
  return (
    <ApiKeyGate>
      <Routes>
        {/* The catalog uses its own header and layout in components/hf. */}
        <Route path="/" element={<DatasetListPage />} />
        <Route path="/datasets" element={<DatasetListPage />} />
        {/* Đặt TRƯỚC route :slug, nếu không "new"/"trash" sẽ bị bắt như một dataset_id */}
        <Route path="/datasets/new" element={<NewDatasetPage />} />
        <Route path="/datasets/trash" element={<TrashPage />} />
        {/* Không tự kiểm is_admin ở route này — trang tự gọi GET, backend trả
            403 nếu không phải admin. Link dẫn tới đây chỉ hiện cho admin
            (Header.tsx/DatasetListPage.tsx qua useCurrentUser()), nhưng gõ
            thẳng URL vẫn phải bị chặn đúng ở backend, không phải ở route. */}
        <Route path="/admin/prelabel" element={<AdminPrelabelConfigPage />} />
        <Route path="/admin/users" element={<AdminUsersPage />} />
        <Route path="/docs/data-dictionary" element={<DataDictionaryPage />} />
        <Route path="/datasets/:slug/*" element={<DetailWithHeader />} />
      </Routes>
    </ApiKeyGate>
  );
}
