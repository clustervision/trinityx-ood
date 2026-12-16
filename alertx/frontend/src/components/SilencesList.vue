<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import axios from 'axios';

interface Silence {
  silence_id: string;
  state: string;
  created_by: string;
  comment: string;
  starts_at: string;
  ends_at: string;
  matchers: { label: string; value: string; regex: boolean; negative: boolean }[];
}

const props = defineProps<{
  modalId: string;
  url: string;
}>();

const emit = defineEmits(["modal-open", "modal-close"]);

const silences = ref<Silence[]>([]);
const status = ref('');
const errorMessage = ref('');
const showExpired = ref(false);
const loading = ref(false);

const shown = computed(() => silences.value.filter(one => showExpired.value || one.state !== 'expired'));

function reason(error: any): string {
  return error.response?.data?.response || error.message;
}

function matcher(one: Silence["matchers"][number]): string {
  const operator = one.regex ? (one.negative ? '!~' : '=~') : (one.negative ? '!=' : '=');
  return `${one.label}${operator}${one.value}`;
}

function when(stamp: string): string {
  const date = new Date(stamp);
  return isNaN(date.getTime()) ? stamp : date.toLocaleString();
}

async function load() {
  loading.value = true;
  errorMessage.value = '';
  try {
    silences.value = (await axios.get(`${props.url}/get_silences`)).data.silences;
  } catch (error) {
    silences.value = [];
    errorMessage.value = `The silences could not be read: ${reason(error)}`;
  }
  try {
    const held = (await axios.get(`${props.url}/get_alertmanager`)).data;
    status.value = `Alertmanager ${held.version || ''}, cluster ${held.cluster?.status || 'unknown'}, `
      + `${(held.cluster?.peers || []).length} peer(s)`;
  } catch (error) {
    status.value = '';
  }
  loading.value = false;
}

async function endNow(one: Silence) {
  if (!window.confirm(`End silence ${one.silence_id} now?`)) {
    return;
  }
  try {
    await axios.post(`${props.url}/expire_silence`, { silence_id: one.silence_id });
  } catch (error) {
    errorMessage.value = `Silence ${one.silence_id} was not ended: ${reason(error)}`;
    return;
  }
  await load();
}

onMounted(() => {
  const modalElement = document.getElementById(props.modalId);
  if (modalElement) {
    modalElement.addEventListener("shown.bs.modal", () => { emit("modal-open"); load(); });
    modalElement.addEventListener("hidden.bs.modal", () => emit("modal-close"));
  }
});
</script>

<template>
  <div class="modal fade" :id="props.modalId" tabindex="-1" aria-labelledby="silencesLabel">
    <div class="modal-dialog modal-xl">
      <div class="modal-content">
        <div class="modal-header">
          <h5 class="modal-title" id="silencesLabel">Silences</h5>
          <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
        </div>
        <div class="modal-body">
          <div v-if="errorMessage" class="alert alert-danger" role="alert">{{ errorMessage }}</div>
          <div class="d-flex justify-content-between align-items-center mb-3">
            <small class="text-muted">{{ status }}</small>
            <div class="form-check">
              <input class="form-check-input" type="checkbox" id="showExpired" v-model="showExpired">
              <label class="form-check-label" for="showExpired">Show expired</label>
            </div>
          </div>
          <p v-if="!loading && !shown.length && !errorMessage">No silences.</p>
          <table v-if="shown.length" class="table table-striped table-bordered">
            <thead>
              <tr>
                <th>State</th>
                <th>Created by</th>
                <th>Comment</th>
                <th>Starts</th>
                <th>Ends</th>
                <th>Matchers</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="one in shown" :key="one.silence_id">
                <td><span class="badge me-1" :class="{'bg-label-success': one.state === 'active', 'bg-label-warning': one.state === 'pending', 'bg-label-secondary': one.state === 'expired'}">{{ one.state }}</span></td>
                <td>{{ one.created_by }}</td>
                <td>{{ one.comment }}</td>
                <td>{{ when(one.starts_at) }}</td>
                <td>{{ when(one.ends_at) }}</td>
                <td><div v-for="(each, index) in one.matchers" :key="index"><code>{{ matcher(each) }}</code></div></td>
                <td><button v-if="one.state !== 'expired'" type="button" class="btn btn-sm btn-warning" @click="endNow(one)">End now</button></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
        </div>
      </div>
    </div>
  </div>
</template>
