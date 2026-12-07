<!--
  Copyright (C) 2026 Genius Dynamics
  SPDX-License-Identifier: GPL-3.0-or-later
-->
<template>
  <cv-grid fullWidth>
    <cv-row>
      <cv-column class="page-title">
        <h2>{{ $t("phpmyadmin.title") }}</h2>
      </cv-column>
    </cv-row>
    <cv-row>
      <cv-column>
        <p class="mg-bottom-md">{{ $t("phpmyadmin.description") }}</p>
      </cv-column>
    </cv-row>
    <cv-row v-if="error.getPhpmyadmin">
      <cv-column>
        <NsInlineNotification
          kind="error"
          :title="$t('action.get-phpmyadmin')"
          :description="error.getPhpmyadmin"
          :showCloseButton="false"
        />
      </cv-column>
    </cv-row>
    <cv-row v-if="current.enabled">
      <cv-column>
        <cv-tile light class="mg-bottom-md">
          <h6 class="mg-bottom-md">{{ $t("phpmyadmin.state") }}</h6>
          <p class="mg-bottom-md">
            <NsTag
              :kind="current.active ? 'green' : 'gray'"
              size="sm"
              :label="
                current.active
                  ? $t('phpmyadmin.running_now')
                  : $t('phpmyadmin.stopped_now')
              "
            />
          </p>
          <p v-if="current.url" class="mg-bottom-md">
            <strong>{{ $t("phpmyadmin.public_url") }}:</strong>
            <a :href="current.url" target="_blank" rel="noreferrer">{{
              current.url
            }}</a>
          </p>
          <p class="mg-bottom-md">
            <strong>{{ $t("phpmyadmin.local_access") }}:</strong>
            {{ $t("phpmyadmin.local_access_description") }}
          </p>
          <NsCodeSnippet
            :copyTooltip="$t('phpmyadmin.copy')"
            :copyFeedback="$t('phpmyadmin.copied')"
            hideExpandButton
            class="mg-bottom-md"
            >{{ tunnelCommand }}</NsCodeSnippet
          >
          <p class="mg-bottom-md">
            {{ $t("phpmyadmin.local_url", { url: localUrl }) }}
          </p>
        </cv-tile>
      </cv-column>
    </cv-row>
    <cv-row>
      <cv-column>
        <cv-tile light>
          <cv-skeleton-text
            v-if="loading.getPhpmyadmin"
            :paragraph="true"
            :line-count="6"
          ></cv-skeleton-text>
          <cv-form v-else @submit.prevent="save">
            <NsToggle
              value="pma_enabled"
              :label="$t('phpmyadmin.enabled')"
              v-model="form.enabled"
              :disabled="loading.save"
            >
              <template slot="text-left">{{
                $t("settings.disabled")
              }}</template>
              <template slot="text-right">{{
                $t("settings.enabled")
              }}</template>
            </NsToggle>
            <template v-if="form.enabled">
              <NsToggle
                value="pma_running"
                :label="$t('phpmyadmin.running')"
                v-model="form.running"
                :disabled="loading.save"
              >
                <template slot="text-left">{{
                  $t("phpmyadmin.stopped")
                }}</template>
                <template slot="text-right">{{
                  $t("phpmyadmin.started")
                }}</template>
              </NsToggle>
              <cv-radio-group
                :legend-text="$t('phpmyadmin.access')"
                :vertical="true"
                class="mg-bottom-md"
              >
                <cv-radio-button
                  v-model="form.access"
                  name="pma_access"
                  value="local"
                  :label="$t('phpmyadmin.access_local')"
                  :disabled="loading.save"
                />
                <cv-radio-button
                  v-model="form.access"
                  name="pma_access"
                  value="host"
                  :label="$t('phpmyadmin.access_host')"
                  :disabled="loading.save"
                />
                <cv-radio-button
                  v-model="form.access"
                  name="pma_access"
                  value="path"
                  :label="$t('phpmyadmin.access_path')"
                  :disabled="loading.save"
                />
              </cv-radio-group>
              <NsTextInput
                v-if="form.access === 'host'"
                v-model.trim="form.host"
                :label="$t('phpmyadmin.host')"
                placeholder="pma.example.org"
                :invalid-message="$t(error.host)"
                :disabled="loading.save"
                ref="host"
              />
              <NsTextInput
                v-if="form.access === 'path'"
                v-model.trim="form.path"
                :label="$t('phpmyadmin.path')"
                placeholder="/phpmyadmin"
                :helper-text="$t('phpmyadmin.path_helper')"
                :invalid-message="$t(error.path)"
                :disabled="loading.save"
                ref="path"
              />
              <template v-if="form.access !== 'local'">
                <NsToggle
                  value="pma_http2https"
                  :label="$t('settings.http_to_https')"
                  v-model="form.http2https"
                  :disabled="loading.save"
                >
                  <template slot="text-left">{{
                    $t("settings.disabled")
                  }}</template>
                  <template slot="text-right">{{
                    $t("settings.enabled")
                  }}</template>
                </NsToggle>
                <NsToggle
                  v-if="form.access === 'host'"
                  value="pma_lets_encrypt"
                  :label="$t('settings.lets_encrypt')"
                  v-model="form.lets_encrypt"
                  :disabled="loading.save"
                >
                  <template slot="text-left">{{
                    $t("settings.disabled")
                  }}</template>
                  <template slot="text-right">{{
                    $t("settings.enabled")
                  }}</template>
                </NsToggle>
                <cv-text-area
                  v-model="form.ip_allowlist_text"
                  :label="$t('sites.ip_allowlist')"
                  :helper-text="$t('phpmyadmin.ip_allowlist_helper')"
                  :invalid-message="$t(error.ip_allowlist)"
                  placeholder="192.168.1.0/24"
                  class="mg-bottom-md"
                  :disabled="loading.save"
                />
                <NsInlineNotification
                  v-if="!form.ip_allowlist_text.trim()"
                  kind="warning"
                  :title="$t('phpmyadmin.public_warning_title')"
                  :description="$t('phpmyadmin.public_warning')"
                  :showCloseButton="false"
                />
              </template>
              <NsToggle
                value="pma_allow_root"
                :label="$t('phpmyadmin.allow_root')"
                v-model="form.allow_root"
                :disabled="loading.save"
              >
                <template slot="text-left">{{
                  $t("settings.disabled")
                }}</template>
                <template slot="text-right">{{
                  $t("settings.enabled")
                }}</template>
              </NsToggle>
              <p class="mg-bottom-md helper">
                {{ $t("phpmyadmin.allow_root_helper") }}
              </p>
              <NsToggle
                value="pma_readonly"
                :label="
                  $t('phpmyadmin.readonly_user', {
                    user: current.readonly_username || 'pma_readonly',
                  })
                "
                v-model="form.readonly_user"
                :disabled="loading.save"
              >
                <template slot="text-left">{{
                  $t("settings.disabled")
                }}</template>
                <template slot="text-right">{{
                  $t("settings.enabled")
                }}</template>
              </NsToggle>
              <NsTextInput
                v-if="form.readonly_user"
                v-model="form.readonly_password"
                type="password"
                autocomplete="new-password"
                :label="$t('phpmyadmin.readonly_password')"
                :helper-text="
                  current.readonly_user
                    ? $t('phpmyadmin.readonly_password_keep')
                    : $t('phpmyadmin.readonly_password_helper')
                "
                :invalid-message="$t(error.readonly_password)"
                :disabled="loading.save"
                ref="readonly_password"
              />
            </template>
            <NsInlineNotification
              v-if="error.save"
              kind="error"
              :title="$t('action.configure-phpmyadmin')"
              :description="error.save"
              :showCloseButton="false"
            />
            <NsButton
              kind="primary"
              :icon="Save20"
              :loading="loading.save"
              :disabled="loading.save || loading.getPhpmyadmin"
            >
              {{ $t("settings.save") }}
            </NsButton>
          </cv-form>
        </cv-tile>
      </cv-column>
    </cv-row>
  </cv-grid>
</template>

<script>
import to from "await-to-js";
import { mapState } from "vuex";
import {
  QueryParamService,
  UtilService,
  TaskService,
  IconService,
  PageTitleService,
} from "@nethserver/ns8-ui-lib";

export default {
  name: "Database",
  mixins: [
    TaskService,
    IconService,
    UtilService,
    QueryParamService,
    PageTitleService,
  ],
  pageTitle() {
    return this.$t("phpmyadmin.title") + " - " + this.appName;
  },
  data() {
    return {
      q: { page: "database" },
      urlCheckInterval: null,
      current: {},
      form: this.emptyForm(),
      loading: { getPhpmyadmin: false, save: false },
      error: {
        getPhpmyadmin: "",
        save: "",
        host: "",
        path: "",
        ip_allowlist: "",
        readonly_password: "",
        running: "",
        enabled: "",
        access: "",
      },
    };
  },
  computed: {
    ...mapState(["instanceName", "core", "appName"]),
    localUrl() {
      return `http://${
        this.current.local_host || "phpmyadmin.localhost"
      }:8888/`;
    },
    tunnelCommand() {
      return `ssh -L 8888:127.0.0.1:${
        this.current.local_port || "<port>"
      } root@<node>`;
    },
  },
  created() {
    this.getPhpmyadmin();
  },
  beforeRouteEnter(to, from, next) {
    next((vm) => {
      vm.watchQueryData(vm);
      vm.urlCheckInterval = vm.initUrlBindingForApp(vm, vm.q.page);
    });
  },
  beforeRouteLeave(to, from, next) {
    clearInterval(this.urlCheckInterval);
    next();
  },
  methods: {
    emptyForm() {
      return {
        enabled: false,
        running: false,
        access: "local",
        host: "",
        path: "/phpmyadmin",
        http2https: true,
        lets_encrypt: false,
        ip_allowlist_text: "",
        allow_root: false,
        readonly_user: false,
        readonly_password: "",
      };
    },
    async getPhpmyadmin() {
      this.loading.getPhpmyadmin = true;
      this.error.getPhpmyadmin = "";
      const eventId = this.getUuid();
      this.core.$root.$once(
        `get-phpmyadmin-completed-${eventId}`,
        (taskContext, taskResult) => {
          const out = taskResult.output;
          this.current = out;
          this.form = {
            enabled: out.enabled,
            running: out.running,
            access: out.access,
            host: out.host,
            path: out.path,
            http2https: out.http2https,
            lets_encrypt: out.lets_encrypt,
            ip_allowlist_text: (out.ip_allowlist || []).join("\n"),
            allow_root: out.allow_root,
            readonly_user: out.readonly_user,
            readonly_password: "",
          };
          this.loading.getPhpmyadmin = false;
        }
      );
      this.core.$root.$once(`get-phpmyadmin-aborted-${eventId}`, () => {
        this.error.getPhpmyadmin = this.$t("error.generic_error");
        this.loading.getPhpmyadmin = false;
      });
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action: "get-phpmyadmin",
          extra: {
            title: this.$t("action.get-phpmyadmin"),
            isNotificationHidden: true,
            eventId,
          },
        })
      );
      if (res[0]) {
        this.error.getPhpmyadmin = this.getErrorMessage(res[0]);
        this.loading.getPhpmyadmin = false;
      }
    },
    allowlist() {
      return this.form.ip_allowlist_text
        .split(/[\s,]+/)
        .map((a) => a.trim())
        .filter((a) => a);
    },
    validate() {
      this.clearErrors(this);
      if (!this.form.enabled) return true;
      let ok = true;
      if (this.form.access === "host" && !this.form.host) {
        this.error.host = "common.required";
        this.focusElement("host");
        ok = false;
      }
      if (this.form.access === "path" && !/^\/[a-z0-9]/.test(this.form.path)) {
        this.error.path = "phpmyadmin.path_not_valid";
        ok = false;
      }
      const re = /^[0-9a-fA-F:.]+(\/[0-9]{1,3})?$/;
      if (!this.allowlist().every((a) => re.test(a))) {
        this.error.ip_allowlist = "sites.ip_allowlist_not_valid";
        ok = false;
      }
      if (
        this.form.readonly_user &&
        !this.current.readonly_user &&
        this.form.readonly_password.length < 12
      ) {
        this.error.readonly_password = "phpmyadmin.readonly_password_too_short";
        ok = false;
      }
      if (
        this.form.readonly_password &&
        this.form.readonly_password.length < 12
      ) {
        this.error.readonly_password = "phpmyadmin.readonly_password_too_short";
        ok = false;
      }
      return ok;
    },
    async save() {
      if (!this.validate()) return;
      const f = this.form;
      const data = { enabled: f.enabled };
      if (f.enabled) {
        Object.assign(data, {
          running: f.running,
          access: f.access,
          path: f.path,
          http2https: f.http2https,
          lets_encrypt: f.access === "host" ? f.lets_encrypt : false,
          ip_allowlist: f.access === "local" ? [] : this.allowlist(),
          allow_root: f.allow_root,
          readonly_user: f.readonly_user,
        });
        if (f.access === "host") data.host = f.host.toLowerCase();
        if (f.readonly_user && f.readonly_password) {
          data.readonly_password = f.readonly_password;
        }
      } else if (this.current.readonly_user) {
        data.readonly_user = false;
      }
      this.loading.save = true;
      this.error.save = "";
      const eventId = this.getUuid();
      const action = "configure-phpmyadmin";
      this.core.$root.$once(`${action}-completed-${eventId}`, () => {
        this.loading.save = false;
        this.getPhpmyadmin();
      });
      this.core.$root.$once(`${action}-aborted-${eventId}`, (taskResult) => {
        console.error(`${action} aborted`, taskResult);
        this.error.save = this.$t("error.generic_error");
        this.loading.save = false;
      });
      this.core.$root.$once(
        `${action}-validation-failed-${eventId}`,
        (validationErrors) => {
          this.loading.save = false;
          const fields = ["host", "path", "ip_allowlist", "readonly_password"];
          for (const e of validationErrors) {
            if (fields.includes(e.parameter)) {
              this.error[e.parameter] = "phpmyadmin." + e.error;
            } else {
              this.error.save = this.$t("phpmyadmin." + e.error);
            }
          }
        }
      );
      const res = await to(
        this.createModuleTaskForApp(this.instanceName, {
          action,
          data,
          extra: { title: this.$t("action.configure-phpmyadmin"), eventId },
        })
      );
      if (res[0]) {
        this.error.save = this.getErrorMessage(res[0]);
        this.loading.save = false;
      }
    },
  },
};
</script>

<style scoped lang="scss">
@import "../styles/carbon-utils";

.mg-bottom-md {
  margin-bottom: 1rem;
}

.helper {
  color: #6f6f6f;
  font-size: 0.75rem;
}
</style>
