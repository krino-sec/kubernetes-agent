{{- /* All the agent may do, whether in the cluster or in one namespace. */ -}}
{{- define "krino-agent.rules" -}}
rules:
  - apiGroups: [""]
    resources: [pods]
    verbs: [get, list]
  - apiGroups: [apps]
    resources: [replicasets]
    verbs: [get, list]
{{- end }}

{{- define "krino-agent.subjects" -}}
subjects:
  - kind: ServiceAccount
    name: {{ .Values.serviceAccount | quote }}
    namespace: {{ .Release.Namespace | quote }}
{{- end }}
