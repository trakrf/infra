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
