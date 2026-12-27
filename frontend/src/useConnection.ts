import { useEffect, useState } from 'react'
import { api } from './api'

async function check(signal: AbortSignal) {
  const [health, ready, schema] = await Promise.all([api.health(signal), api.ready(signal), api.schema(signal)])
  return { health, ready, schema }
}

type Connection = Awaited<ReturnType<typeof check>>

export function useConnection() {
  const [connection, setConnection] = useState<Connection>()
  const [revision, setRevision] = useState(0)
  function refresh() {
    setConnection(undefined)
    setRevision(n => n + 1)
  }

  useEffect(() => {
    const controller = new AbortController()
    check(controller.signal).then(result => {
      if (!controller.signal.aborted) setConnection(result)
    })
    return () => controller.abort()
  }, [revision])

  return { connection, refresh }
}
