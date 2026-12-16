import { Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { NAV } from './components/nav';
import { JobDetail } from './pages/JobDetail';
import { Jobs } from './pages/Jobs';
import { NotImplemented } from './pages/NotImplemented';
import { Overview } from './pages/Overview';
import { ProjectDetail } from './pages/ProjectDetail';
import { Projects } from './pages/Projects';
import { RepositoryDetail } from './pages/RepositoryDetail';
import { ExplorerHome } from './pages/explorer/ExplorerHome';
import { FileView } from './pages/explorer/FileView';
import { FunctionView } from './pages/explorer/FunctionView';
import { VersionExplorer } from './pages/explorer/VersionExplorer';

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="projects" element={<Projects />} />
        <Route path="projects/:projectId" element={<ProjectDetail />} />
        <Route path="repositories/:repositoryId" element={<RepositoryDetail />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="jobs/:jobId" element={<JobDetail />} />
        <Route path="explorer" element={<ExplorerHome />} />
        <Route path="explorer/:versionId" element={<VersionExplorer />} />
        <Route path="explorer/:versionId/files/:fileId" element={<FileView />} />
        <Route path="explorer/:versionId/functions/:functionId" element={<FunctionView />} />
        {NAV.filter((n) => n.milestone).map((n) => (
          <Route key={n.path} path={n.path.slice(1)} element={<NotImplemented title={n.label} milestone={n.milestone!} />} />
        ))}
        <Route path="*" element={<NotImplemented title="Not found" milestone={1} />} />
      </Route>
    </Routes>
  );
}
