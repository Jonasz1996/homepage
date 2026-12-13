import assert from 'node:assert/strict'
import { test } from 'node:test'
import { promptFor } from './prompt.js'

test('terminaltitel uit het adres, zonder vaste naam', () => {
  assert.equal(promptFor('homepage.example.com'), 'root@homepage:~#')
  assert.equal(promptFor('192.168.1.20'), 'root@homepage:~#')
  assert.equal(promptFor('[::1]'), 'root@homepage:~#')
  assert.equal(promptFor('localhost'), 'root@localhost:~#')
  assert.equal(promptFor(''), 'root@homepage:~#')
  assert.equal(promptFor('<script>.x'), 'root@script:~#')
})
