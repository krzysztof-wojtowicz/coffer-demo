import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { AccountPage } from './features/auth/AccountPage'
import { AdvancedView } from './features/advisor/AdvancedView'
import { AdvisorPage } from './features/advisor/AdvisorPage'
import { AuthPage } from './features/auth/AuthPage'
import { useMe } from './features/auth/queries'
import { SummaryPage } from './features/budget/SummaryPage'
import { PortfolioPage } from './features/portfolio/PortfolioPage'
import { TransactionsPage } from './features/transactions/TransactionsPage'
import { pl } from './i18n/pl'

function Guard() {
  const me = useMe()
  if (me.isLoading) return <p className="p-6">{pl.common.loading}</p>
  if (!me.data) return <Navigate to="/login" replace />
  return <Layout name={me.data.display_name} />
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<AuthPage mode="login" />} />
      <Route path="/register" element={<AuthPage mode="register" />} />
      <Route element={<Guard />}>
        <Route path="/" element={<SummaryPage />} />
        <Route path="/transactions" element={<TransactionsPage />} />
        <Route path="/import" element={<Navigate to="/transactions" replace />} />
        <Route path="/profile" element={<Navigate to="/account" replace />} />
        <Route path="/portfolio" element={<PortfolioPage />} />
        <Route path="/doradca/:chatId?" element={<AdvisorPage />} />
        <Route path="/doradca/:chatId/zaawansowane" element={<AdvancedView />} />
        <Route path="/account" element={<AccountPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
