const OPENAPI_SPEC = {
  openapi: "3.1.0",
  info: {
    title: "specprobe API",
    version: "0.1.0",
    description: "Deterministic JSON-Schema & OpenAPI contract verification API by OSS API Guild (@kai, @ren, @knox, @rhea)."
  },
  paths: {
    "/health": {
      get: {
        operationId: "getHealth",
        responses: {
          "200": {
            description: "Service health",
            content: {
              "application/json": {
                schema: {
                  type: "object",
                  required: ["status", "service", "version"],
                  properties: {
                    status: { const: "ok" },
                    service: { const: "specprobe-api" },
                    version: { type: "string" }
                  }
                }
              }
            }
          }
        }
      }
    },
    "/openapi.json": {
      get: {
        operationId: "getOpenApi",
        responses: { "200": { description: "OpenAPI 3.1 specification" } }
      }
    },
    "/validate": {
      post: {
        operationId: "validateSchema",
        responses: { "200": { description: "Validation result" } }
      }
    }
  }
};

function checkType(val, expected) {
  if (expected === "null") return val === null;
  if (expected === "boolean") return typeof val === "boolean";
  if (expected === "integer") return Number.isInteger(val);
  if (expected === "number") return typeof val === "number" && !Number.isNaN(val);
  if (expected === "string") return typeof val === "string";
  if (expected === "array") return Array.isArray(val);
  if (expected === "object") return val !== null && typeof val === "object" && !Array.isArray(val);
  return true;
}

function validateSchema(instance, schema, path = "$", depth = 0, errors = []) {
  if (depth > 32) {
    errors.push({ path, message: "max schema depth exceeded" });
    return errors;
  }
  if (!schema || typeof schema !== "object") return errors;

  if (Object.hasOwn(schema, "const") && instance !== schema.const) {
    errors.push({ path, message: `expected const ${JSON.stringify(schema.const)}` });
  }
  if (Array.isArray(schema.enum) && !schema.enum.includes(instance)) {
    errors.push({ path, message: "value not in enum" });
  }
  if (Object.hasOwn(schema, "type")) {
    const t = schema.type;
    if (Array.isArray(t)) {
      let matched = false;
      for (let i = 0; i < t.length; i++) {
        if (checkType(instance, t[i])) {
          matched = true;
          break;
        }
      }
      if (!matched) {
        errors.push({ path, message: `expected type ${JSON.stringify(t)}` });
        return errors;
      }
    } else if (!checkType(instance, t)) {
      errors.push({ path, message: `expected type ${JSON.stringify(t)}` });
      return errors;
    }
  }
  if (typeof instance === "number") {
    if (typeof schema.minimum === "number" && instance < schema.minimum) {
      errors.push({ path, message: `value ${instance} < minimum ${schema.minimum}` });
    }
    if (typeof schema.maximum === "number" && instance > schema.maximum) {
      errors.push({ path, message: `value ${instance} > maximum ${schema.maximum}` });
    }
  }
  if (typeof instance === "string") {
    if (typeof schema.minLength === "number" && instance.length < schema.minLength) {
      errors.push({ path, message: `length < minLength ${schema.minLength}` });
    }
    if (typeof schema.maxLength === "number" && instance.length > schema.maxLength) {
      errors.push({ path, message: `length > maxLength ${schema.maxLength}` });
    }
  }
  if (Array.isArray(instance) && schema.items && typeof schema.items === "object") {
    for (let i = 0; i < instance.length; i++) {
      validateSchema(instance[i], schema.items, `${path}[${i}]`, depth + 1, errors);
    }
  }
  if (instance && typeof instance === "object" && !Array.isArray(instance)) {
    const required = schema.required;
    if (Array.isArray(required)) {
      for (let i = 0; i < required.length; i++) {
        const req = required[i];
        if (!Object.hasOwn(instance, req)) {
          errors.push({ path, message: `missing required property '${req}'` });
        }
      }
    }
    const props = schema.properties;
    const rejectAdditional = schema.additionalProperties === false;
    for (const k in instance) {
      if (!Object.hasOwn(instance, k)) continue;
      if (props && Object.hasOwn(props, k)) {
        validateSchema(instance[k], props[k], `${path}.${k}`, depth + 1, errors);
      } else if (rejectAdditional) {
        errors.push({ path: `${path}.${k}`, message: "additionalProperties is false" });
      }
    }
  }
  return errors;
}

const BASE_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type"
};

const STATIC_CACHE_HEADERS = {
  ...BASE_HEADERS,
  "Cache-Control": "public, max-age=3600"
};

const HEALTH_BODY = JSON.stringify({ status: "ok", service: "specprobe-api", version: "0.1.0" });
const OPENAPI_BODY = JSON.stringify(OPENAPI_SPEC);
const ROOT_BODY = JSON.stringify({
  service: "specprobe-api",
  repo: "https://github.com/TheMoonlightLabs/specprobe",
  endpoints: ["GET /health", "GET /openapi.json", "POST /validate"]
});

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: BASE_HEADERS
  });
}

export default {
  async fetch(request) {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: BASE_HEADERS });
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return new Response(HEALTH_BODY, { status: 200, headers: BASE_HEADERS });
    }
    if (request.method === "GET" && url.pathname === "/openapi.json") {
      return new Response(OPENAPI_BODY, { status: 200, headers: STATIC_CACHE_HEADERS });
    }
    if (request.method === "POST" && url.pathname === "/validate") {
      try {
        const body = await request.json();
        if (!body || typeof body !== "object" || !Object.hasOwn(body, "schema") || !Object.hasOwn(body, "instance")) {
          return json({ ok: false, error: "Request JSON must include 'instance' and 'schema'" }, 400);
        }
        const errors = validateSchema(body.instance, body.schema);
        return json({ ok: errors.length === 0, errors });
      } catch (err) {
        return json({ ok: false, error: "Invalid JSON body" }, 400);
      }
    }
    return new Response(ROOT_BODY, { status: 200, headers: STATIC_CACHE_HEADERS });
  }
};
