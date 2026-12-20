<script>
  import Maintenance from './Maintenance.svelte'
  import Modal from './Modal.svelte'
  import { t } from './i18n.js'

  // Alle geplande onderhoudsvensters, voor services en groepen.
  let { onclose, services = [], groups = [] } = $props()
</script>

<Modal title={`crontab -e # ${t('gepland.titel')}`} {onclose}>
  <Maintenance {services} {groups} />
</Modal>
