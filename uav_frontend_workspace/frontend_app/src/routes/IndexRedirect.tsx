import { Navigate, useLocation } from 'react-router-dom'

export function IndexRedirect() {
  return <Navigate replace to={{ pathname: '/mission-control', search: useLocation().search }} />
}
