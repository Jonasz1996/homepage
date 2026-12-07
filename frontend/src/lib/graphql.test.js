import { test } from 'node:test'
import assert from 'node:assert/strict'
import { graphqlRead } from './apicalls.js'

test('een GraphQL-query leest alleen, een mutation niet', () => {
  assert.equal(graphqlRead('POST', '/graphql', '{"query": "query { viewer { x } }"}'), true)
  assert.equal(graphqlRead('POST', '/graphql', '{"query": "mutation { x }"}'), false)
  assert.equal(graphqlRead('POST', '/api/command', '{}'), false)
  assert.equal(graphqlRead('GET', '/graphql', 'x'), false)
  assert.equal(graphqlRead('POST', '/graphql', ''), false)
})
