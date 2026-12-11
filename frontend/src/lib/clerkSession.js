// Bridge between Clerk (React) and the API client: when someone is signed in
// with Clerk, every API call carries a fresh Clerk session token.
let tokenGetter = null
let signOutFn = null

export function connectClerk({ getToken, signOut }) {
  tokenGetter = getToken
  signOutFn = signOut
}

export async function clerkToken() {
  if (!tokenGetter) return null
  try {
    return await tokenGetter()
  } catch {
    return null
  }
}

export async function clerkSignOut() {
  if (!signOutFn) return
  try {
    await signOutFn()
  } catch {
    // already signed out
  }
}
