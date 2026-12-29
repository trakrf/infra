{{- define "trakrf-mosquitto.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "trakrf-mosquitto.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "trakrf-mosquitto.labels" -}}
app.kubernetes.io/name: {{ include "trakrf-mosquitto.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: trakrf
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "trakrf-mosquitto.selectorLabels" -}}
app.kubernetes.io/name: {{ include "trakrf-mosquitto.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/*
  The backend's own broker login for this environment: trakrf-backend-<env>,
  from the namespace (trakrf-<env>). `just mosquitto-secrets` creates the same
  names. Every broker has the same password file, so this is what keeps one
  environment's backend login from doing anything on another's broker.
*/}}
{{- define "trakrf-mosquitto.backendUser" -}}
trakrf-backend-{{ trimPrefix "trakrf-" .Release.Namespace }}
{{- end -}}

{{/* What the org-logins sidecar and its init container share. */}}
{{- define "trakrf-mosquitto.orgLoginsContainer" -}}
image: {{ .Values.orgLogins.image }}
imagePullPolicy: {{ .Values.image.pullPolicy }}
env:
  - name: SYNC_SECONDS
    value: {{ .Values.orgLogins.syncSeconds | quote }}
  - name: PGHOST
    value: {{ required "orgLogins.db.host must be set" .Values.orgLogins.db.host }}
  - name: PGDATABASE
    value: {{ .Values.orgLogins.db.name }}
  - name: PGSSLMODE
    value: verify-full
  - name: PGSSLROOTCERT
    value: /mosquitto/db-ca/ca.crt
  - name: PGCONNECT_TIMEOUT
    value: "5"
  - name: PGUSER
    valueFrom:
      secretKeyRef:
        name: {{ .Values.orgLogins.db.secret }}
        key: username
  - name: PGPASSWORD
    valueFrom:
      secretKeyRef:
        name: {{ .Values.orgLogins.db.secret }}
        key: password
securityContext:
  allowPrivilegeEscalation: false
  capabilities:
    drop:
      - ALL
  readOnlyRootFilesystem: true
  runAsNonRoot: true
  runAsUser: 1883
  runAsGroup: 1883
volumeMounts:
  - name: mosquitto-config
    mountPath: /mosquitto/config
    readOnly: true
  - name: mosquitto-auth
    mountPath: /mosquitto/auth
    readOnly: true
  - name: mosquitto-run
    mountPath: /mosquitto/run
  - name: db-ca
    mountPath: /mosquitto/db-ca
    readOnly: true
resources:
  {{- toYaml .Values.orgLogins.resources | nindent 2 }}
{{- end -}}
