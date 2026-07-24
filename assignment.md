
Assignment


Functional Requirements

Develop an application to support creating, getting and updating leads. A lead is a form PUBLICLY available for prospects to fill in, the required fields include,

    first name

    last name

    email

    resume / CV

Once the lead is submitted by a prospect, the application will send emails to both the prospect and an attorney inside the company.

In addition, the application powers an internal UI guarded by auth to render a list of leads with all the information filled in by the prospect. Each lead also has a state, it starts with a PENDING state and transitions to REACHED_OUT when marked manually by an attorney after he / she reaches out to the prospect.


Tech Requirements

    Create a system design to fulfill the above requirements
    The APIs need to be implemented using FastAPI and the web app using NextJS
    Add a storage to persist data and integrate with an email service (Use Redis + postgres)
    Properly structure the code similar to how you would for a production level repo. As a Senior Engineer would.
