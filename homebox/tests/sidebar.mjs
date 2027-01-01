#!/usr/bin/env node
// Opens Homebox in a real browser the way the Home Assistant sidebar does, and
// checks that the people smoke.sh made up are signed in as themselves. What the
// API does is checked there; this covers the pages on top of it.
//
// It speaks to chromedriver directly, so there is nothing to install: GitHub's
// runners come with it.
//
//   node sidebar.mjs <address of Homebox through Ingress>
import { spawn } from "node:child_process";

const target = `${process.argv[2]}/`;
const port = 9515;
const driver = spawn("chromedriver", [`--port=${port}`, "--log-level=SEVERE"], { stdio: "inherit" });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function call(method, path, body) {
  const response = await fetch(`http://127.0.0.1:${port}${path}`, {
    method,
    body: body && JSON.stringify(body),
  });
  const { value } = await response.json();
  if (!response.ok) throw new Error(`${method} ${path}: ${value.message}`);
  return value;
}

async function until(what, check) {
  let last;
  for (let attempt = 0; attempt < 60; attempt++) {
    try {
      last = await check();
      if (last) return last;
    } catch (error) {
      last = error.message;
    }
    await sleep(250);
  }
  throw new Error(`timed out waiting for ${what} (last: ${last})`);
}

let session;
try {
  await until("chromedriver", async () => (await call("GET", "/status")).ready);
  const created = await call("POST", "/session", {
    capabilities: {
      alwaysMatch: {
        "goog:chromeOptions": { args: ["--headless=new", "--no-sandbox", "--window-size=1400,1000"] },
      },
    },
  });
  session = `/session/${created.sessionId}`;

  const run = (script, ...args) => call("POST", `${session}/execute/sync`, { script, args });
  const open = () => call("POST", `${session}/url`, { url: target });
  const path = () => run("return location.pathname");
  const shows = selector => run("return !!document.querySelector(arguments[0])", selector);
  const click = selector => run("document.querySelector(arguments[0]).click()", selector);
  const greets = name =>
    until(`the page to greet ${name}`, async () =>
      (await path()).endsWith("/home") && (await run("return document.body.innerText")).includes(name));
  // Who Home Assistant says is at the sidebar; see smoke.sh. The browser, and
  // with it every cookie Homebox set, stays the same.
  const become = user => run("document.cookie = `ha_user=${arguments[0]}; path=/`", user);

  const button = '[data-testid="home-assistant-login-button"]';
  const logout = '[data-testid="logout-button"]';

  // Nobody Home Assistant knows: the login form, without the button.
  await open();
  await until("the login form", () => shows("#login-form"));
  await sleep(1000);
  if (await shows(button)) throw new Error("offered to sign in somebody Home Assistant did not name");

  await become("alice");
  await open();
  await greets("Alice Example");

  // The same browser, somebody else signed in to Home Assistant.
  await become("bob");
  await open();
  await greets("Bob Example");

  // Signing out is not undone by the next page.
  await click(logout);
  await until("the login page after signing out", () => shows(button));
  await sleep(2000);
  if (!(await shows(button))) throw new Error("signed straight back in after signing out");
  await open();
  await until("the login page to stay", () => shows(button));
  await sleep(2000);
  if (!(await shows(button))) throw new Error("signed back in after signing out and reloading");

  await click(button);
  await greets("Bob Example");
  console.log("sidebar: everybody is signed in as themselves");
} catch (error) {
  console.error(`sidebar: ${error.message}`);
  if (session) {
    const page = await call("POST", `${session}/execute/sync`, {
      script: "return location.href + '\\n' + document.body.innerText",
      args: [],
    }).catch(() => "");
    console.error(page);
  }
  process.exitCode = 1;
} finally {
  if (session) await call("DELETE", session).catch(() => {});
  driver.kill();
}
