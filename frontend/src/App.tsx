import { BrowserRouter as Router, Routes, Route, Link } from 'react-router-dom';
import LandlordDashboard from './pages/LandlordDashboard';
import OpsView from './pages/OpsView';
import './index.css';

function App() {
  return (
    <Router>
      <div className="app-container">
        <nav className="nav-bar">
          <ul>
            <li><Link to="/">Landlord Dashboard</Link></li>
            <li><Link to="/ops">Ops / God View</Link></li>
          </ul>
        </nav>
        <main className="main-content">
          <Routes>
            <Route path="/" element={<LandlordDashboard />} />
            <Route path="/ops" element={<OpsView />} />
          </Routes>
        </main>
      </div>
    </Router>
  );
}

export default App;
