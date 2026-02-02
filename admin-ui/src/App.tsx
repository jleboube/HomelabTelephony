import { useState } from 'react';
import { Sidebar } from './components/Sidebar';
import { Dashboard } from './components/Dashboard';
import { CallHistory } from './components/CallHistory';
import { CallDetail } from './components/CallDetail';
import { Dialer } from './components/Dialer';
import { Settings } from './components/Settings';
import { Logs } from './components/Logs';

function App() {
  const [currentView, setCurrentView] = useState('dashboard');

  const handleNavigate = (view: string) => {
    setCurrentView(view);
  };

  const renderView = () => {
    // Handle call detail view
    if (currentView.startsWith('call:')) {
      const callId = currentView.split(':')[1];
      return (
        <CallDetail
          callId={callId}
          onBack={() => handleNavigate('dashboard')}
        />
      );
    }

    switch (currentView) {
      case 'dashboard':
        return <Dashboard onNavigate={handleNavigate} />;
      case 'calls':
        return (
          <CallHistory
            onSelectCall={(callId) => handleNavigate(`call:${callId}`)}
          />
        );
      case 'history':
        return (
          <CallHistory
            onSelectCall={(callId) => handleNavigate(`call:${callId}`)}
          />
        );
      case 'dialer':
        return (
          <Dialer
            onBack={() => handleNavigate('dashboard')}
            onCallStarted={(callId) => handleNavigate(`call:${callId}`)}
          />
        );
      case 'settings':
        return <Settings onBack={() => handleNavigate('dashboard')} />;
      case 'logs':
        return <Logs onBack={() => handleNavigate('dashboard')} />;
      default:
        return <Dashboard onNavigate={handleNavigate} />;
    }
  };

  return (
    <div className="flex h-screen bg-gray-50">
      <Sidebar currentView={currentView} onNavigate={handleNavigate} />
      <main className="flex-1 overflow-auto">{renderView()}</main>
    </div>
  );
}

export default App;
