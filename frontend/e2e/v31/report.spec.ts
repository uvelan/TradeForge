import { expect, test, type Page } from "@playwright/test"
import { join } from "node:path"

const endpoint = "/api/v31/report"
const button = (page: Page, name:string) => page.getByRole("button",{name,exact:true})

async function checkLayout(page:Page, name:string) {
  await page.evaluate(()=>document.fonts.ready.then(()=>undefined))
  expect(await page.evaluate(()=>document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  if (process.env.TF_V31_SCREENSHOTS) {
    await page.screenshot({path:join(process.env.TF_V31_SCREENSHOTS, name+".png"), fullPage:true, animations:"disabled"})
  }
}

test("Protection, receipt comparisons and research use only the synthetic report", async ({page})=>{
  const calls:string[] = []
  page.on("request", request=>{
    const url = new URL(request.url())
    if (url.pathname.startsWith("/api/") || request.method() !== "GET") {
      calls.push(request.method()+" "+url.pathname+url.search)
    }
  })
  await page.setViewportSize({width:1440,height:1024})
  await page.goto("/?v31")
  await expect(page.getByText("Synthetic snapshot",{exact:true})).toBeVisible()
  await expect(page.getByRole("heading",{name:"Reduction authority expired"})).toBeVisible()
  await expect(page.getByText("Stale projection",{exact:true})).toBeVisible()
  await expect(page.getByRole("listitem").filter({hasText:"Recorder"})).toContainText("Stale")
  await expect(page.getByRole("listitem").filter({hasText:"Observer"})).toContainText("Stale")
  await expect(page.getByText("Post-window settlement",{exact:false})).toBeVisible()
  await checkLayout(page,"desktop-protection")
  await page.getByText("Session close and book returns").click()
  for (const [name,count] of [["Original",6],["V3",12]] as const) {
    await expect(page.getByRole("table",{name:name+" book returns"}).locator("tbody tr")).toHaveCount(count)
  }
  await page.getByText("Session close and book returns").click()
  await button(page,"Protection").focus()
  await page.keyboard.press("Tab")
  await expect(button(page,"Comparison")).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(button(page,"P15")).toHaveAttribute("aria-pressed","true")
  await expect(page.getByText(/Delivery is unknown/)).toBeVisible()
  await checkLayout(page,"desktop-comparison")
  const table = page.getByRole("table",{name:"Policy comparison"})
  for (const [parent,role,detail] of [
    ["P14","Gap Retest","-$0.90"],["P15","Trend Alignment","-$0.95"],
    ["P34","Exposure Guard","Event hint · Stale"],["P37","Trend Alignment","-$2.10"],
    ["P38","Setup Quality","Event hint · Paused"],["P63","Exposure Guard","Risk increase"],
    ["P75","Gap Retest","-$1.10"],
  ]) {
    await button(page,parent).click()
    await expect(button(page,parent)).toHaveAttribute("aria-pressed","true")
    await expect(table.getByRole("row").filter({hasText:role})).toContainText(detail)
    await button(page,role).click()
    await expect(page.getByRole("heading",{name:role+" receipt"})).toBeVisible()
    await expect(page.getByRole("complementary")).toContainText(/[0-9a-f]{64}/)
  }
  await button(page,"Original").click()
  await expect(button(page,"Exposure Guard")).toHaveCount(0)
  await expect(table.locator("tbody tr")).toHaveCount(3)
  await expect(table).not.toContainText("-$1.10")
  await button(page,"Research").click()
  await expect(page.getByText("Release review",{exact:true})).toBeVisible()
  await expect(page.getByText("Remaining budget (USD)",{exact:true})).toBeVisible()
  expect(calls).toEqual(["GET "+endpoint])
})

test("Tablet and mobile keep content in the document flow",async({page})=>{
  await page.setViewportSize({width:820,height:1180})
  await page.goto("/?v31")
  await expect(page.getByText("Synthetic snapshot",{exact:true})).toBeVisible()
  await checkLayout(page,"tablet-protection")
  await page.setViewportSize({width:390,height:844})
  await checkLayout(page,"mobile-protection")
  await button(page,"Comparison").click()
  await expect(page.getByText(/Delivery is unknown/)).toBeVisible()
  await checkLayout(page,"mobile-comparison")
  await button(page,"Original").click()
  await button(page,"P75").click()
  await expect(button(page,"P75")).toHaveAttribute("aria-pressed","true")
  await page.setViewportSize({width:320,height:700})
  await checkLayout(page,"narrow-comparison")
})

for (const status of [200,503]) {
  test("Unavailable evidence fails closed (HTTP "+status+")",async({page})=>{
    await page.route("**"+endpoint,route=>route.fulfill({status,json:{version:1,mode:"synthetic",message:"internal detail"}}))
    await page.goto("/?v31")
    await expect(page.getByRole("alert")).toContainText("Report unavailable")
    await expect(page.getByText("internal detail")).toHaveCount(0)
    await expect(page.getByRole("button")).toHaveCount(0)
  })
}
