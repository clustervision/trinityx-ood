<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import axios from 'axios';
import { Modal } from 'bootstrap';

const startAt = ref('');
const endAt = ref('');
const comment = ref('');
const errorMessage = ref<string[]>([]);

const useDateTime = ref("false")  // toggle

const days = ref(0)
const hours = ref(0)
const minutes = ref(0)

function blockInvalidKeys(event: Event) {
  const invalidKeys = ['-', '+', 'e', '.', 'E']
  const key = (event as KeyboardEvent).key;
  if (invalidKeys.includes(key)) {
    event.preventDefault()
  }
}

function validateDays(event: Event) {
  const target = event.target as HTMLInputElement | null;
  if (!target) {
    days.value = 0;
    return;
  }
  const value = parseInt(target.value);
  if (isNaN(value)) {
    days.value = 0
  } else if (value > 30) {
    days.value = 30
  } else if (value < 0) {
    days.value = 0
  } else {
    days.value = value
  }
}

async function applySilence() {
  errorMessage.value = [];
  // trixd starts a silence now unless starts_at plans it ahead, and refuses a start in the past itself
  const starting: { starts_at?: string } = {};
  // a half-filled start reads as empty, which would start the silence now
  const startInput = document.getElementById('startAt') as HTMLInputElement | null;
  if (startInput?.validity.badInput) {
    errorMessage.value.push(`Start time is incomplete.`);
    return;
  }
  if (startAt.value !== '') {
    const startDate = new Date(startAt.value);
    if (isNaN(startDate.getTime())) {
      errorMessage.value.push(`Start time is not a date and time.`);
      return;
    }
    starting.starts_at = startDate.toISOString();
  }
  // it ends after a duration, counted from its start, or at a given time
  const ending: { duration?: string; ends_at?: string } = {};
  if (useDateTime.value === 'false') {
    const total = days.value * 1440 + hours.value * 60 + minutes.value;
    if (!total) {
      errorMessage.value.push(`Please Provide either day or hours or minutes or combinations of them.`);
      return;
    }
    ending.duration = `${total}m`;
  } else {
    const endDate = new Date(endAt.value);
    if (endAt.value === '' || isNaN(endDate.getTime())) {
      errorMessage.value.push(`End time is required.`);
      return;
    }
    if (endDate <= new Date(starting.starts_at || Date.now())) {
      errorMessage.value.push(starting.starts_at ? `End time must be after the start time.` : `End time must be in the future.`);
      return;
    }
    ending.ends_at = endDate.toISOString();
  }

  for (const alert of props.alerts) {
    const matchers = [{ label: "alertname", value: alert.alert }];
    if (alert.hostname) {
      matchers.push({ label: "hostname", value: alert.hostname });
    }
    const payload = { matchers, comment: comment.value || "Silence for maintenance", ...starting, ...ending };
    try {
      const response = await axios.post(`${props.url}/save_silence`, payload);
      const done = starting.starts_at ? `will be silenced from ${new Date(response.data.starts_at).toLocaleString()}` : 'silenced';
      const message = `Alert ${alert.alert} ${done} by ${response.data.created_by}. Silence ID: ${response.data.silence_id}`;
      emit('silence-message', message);
    } catch (error: any) {
      errorMessage.value.push(`Alert ${alert.alert} was not silenced: ${error.response?.data?.response || error.message}`);
    }
  }
  if (errorMessage.value.length === 0) {
    const modalEl = document.getElementById(props.modalId);
    if (modalEl) {
      (Modal.getInstance(modalEl) || new Modal(modalEl)).hide();
    }
  }
}

const props = defineProps<{
  alerts: { alert: string; hostname: string }[];
  modalId: string;
  url: string;
}>();

const emit = defineEmits(["silence-message", "modal-open", "modal-close"]);

onMounted(() => {
  const modalElement = document.getElementById(props.modalId);
  if (modalElement) {
    modalElement.addEventListener("shown.bs.modal", () => emit("modal-open"));
    modalElement.addEventListener("hidden.bs.modal", () => {
      emit("modal-close");
      startAt.value = '';
      // a half-filled start is already '' to Vue, which then leaves the field as it is
      const startInput = document.getElementById('startAt') as HTMLInputElement | null;
      if (startInput) {
        startInput.value = '';
      }
      endAt.value = '';
      comment.value = '';
      errorMessage.value = [];
    });
  }
});

onUnmounted(() => {
  const modalElement = document.getElementById(props.modalId);
  if (modalElement) {
    modalElement.removeEventListener("shown.bs.modal", () => emit("modal-open"));
    modalElement.removeEventListener("hidden.bs.modal", () => emit("modal-close"));
  }
});
</script>

<style scoped>
.modal-body {
  max-height: 650px;
  overflow-y: auto;
}
.silent-choose {
  background-color: #cbdef0; /* light blue */
}
</style>

<template>
  <div>
    <!-- Modal -->
    <div class="modal fade" :id="props.modalId" tabindex="-1" aria-labelledby="modalLabel">
      <div class="modal-dialog modal-xl">
        <div class="modal-content">
          <div class="modal-header">
            <h5 class="modal-title" id="modalLabel">Silent Alert(s)</h5>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="modal-body">

            <div v-for="(msg, index) in errorMessage" :key="index" class="alert alert-danger" role="alert">{{ msg }}</div>
            <form>
              <div class="row g-3 mb-4">

                <div class="col-md-6">
                  <label for="startAt" class="form-label">Start Time</label>
                  <input type="datetime-local" class="form-control" id="startAt" v-model="startAt" aria-describedby="startAtHelp">
                  <div id="startAtHelp" class="form-text">Optional. Leave empty to start now.</div>
                </div>

                <div class="col-12 p-3 rounded border silent-choose">
                  <label class="form-label d-block">Silent Until</label>
                  <div class="form-check form-check-inline">
                    <input class="form-check-input" type="radio" id="fromNow" value="false" v-model="useDateTime">
                    <label class="form-check-label" for="fromNow">For a Duration</label>
                  </div>
                  <div class="form-check form-check-inline">
                    <input class="form-check-input" type="radio" id="fromTime" value="true" v-model="useDateTime">
                    <label class="form-check-label" for="fromTime">Until a Specific Time</label>
                  </div>
                </div>
                
                <!-- Option 1: Datetime-local inputs -->
                <template v-if="useDateTime === 'true'">
                  <div class="col-md-6">
                    <label for="endAt" class="form-label">End Time</label>
                    <input type="datetime-local" class="form-control" id="endAt" v-model="endAt">
                  </div>
                </template>

                <!-- Option 2: Day / Hour / Minute -->
                <template v-else>
                  <div class="col-md-4">
                    <label for="days" class="form-label">Days</label>
                    <input type="number" class="form-control" id="days" v-model.number="days" min="0" max="30" @keydown="blockInvalidKeys" @input="validateDays" @paste.prevent >
                  </div>
                  <div class="col-md-4">
                    <label for="hours" class="form-label">Hours</label>
                    <input type="number" class="form-control" id="hours" v-model.number="hours" min="0" max="23" @keydown="blockInvalidKeys">
                  </div>
                  <div class="col-md-4">
                    <label for="minutes" class="form-label">Minutes</label>
                    <input type="number" class="form-control" id="minutes" v-model.number="minutes" min="0" max="59" @keydown="blockInvalidKeys">
                  </div>
                </template>
              </div>
              <div class="row g-3 mb-4">
                <div class="col-md-10">
                  <label for="comment" class="form-label">Comment</label>
                  <textarea type="text" class="form-control" id="comment" placeholder="Comment" v-model="comment"></textarea>
                </div>
                <div class="col-md-2 d-flex align-items-end">
                  <button type="button" class="btn btn-primary w-100" @click="applySilence">Apply Silence</button>
                </div>
              </div>
            </form>

            <table class="table table-striped table-bordered">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Alert</th>
                  <th>Hostname</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(alert, index) in props.alerts" :key="index">
                  <td>{{ index + 1 }}</td>
                  <td>{{ alert.alert }}</td>
                  <td>{{ alert.hostname }}</td>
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
  </div>
</template>
