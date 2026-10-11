export function navigationFirstParts(routeName, superAdmin = false, teamAccess = superAdmin) {
  const owners = teamAccess ? ['adminUsers'] : []
  const routes = {
    console: ['core', 'instances'],
    'console-instances': ['core', 'instances', ...owners],
    'console-settings': ['core', 'settings'],
    accounts: ['core', ...owners],
    audit: ['audit'],
    revenue: ['revenue'],
    management: ['management'],
  }
  return routes[routeName] || ['core', 'instances']
}
