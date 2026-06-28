import streamlit as st

# Optional: require login
if "logged_in" not in st.session_state or not st.session_state.logged_in:
    st.error("Please log in first.")
    st.stop()

st.title("Wellness Resource Hub")

# --- Safety note ---
st.warning(
    "If you or someone else is in immediate danger, seek help immediately. "
    "This page shows resources and links, but does not place calls."
)

# Decide which section to expand based on what homepage set
focus = st.session_state.get("hub_focus", "wellness")  # "wellness" | "academic" | "diet"

# -------------------------
# Health / Crisis Resources
# -------------------------
with st.expander("Health & Wellness Support", expanded=(focus == "wellness")):
    st.subheader("Al-Rashid Health and Wellness Center (Lawrenceville)")
    st.write("Phone: (609) 896-0391")  # matches Lawrenceville directory :contentReference[oaicite:2]{index=2}

    if st.button("Show Health Center Info", key="show_health_center"):
        st.info("Al-Rashid Health and Wellness Center\nPhone: (609) 896-0391")

    st.divider()

    st.subheader("Crisis Support (Safe Buttons)")
    col1, col2, col3 = st.columns(3)

    with col1:
        if st.button("Show 988 Lifeline Info", key="show_988"):
            st.info("988 Suicide & Crisis Lifeline\nCall/Text: 988\nChat available online.")

        # This is a link (not a call)
        st.link_button("Open 988 Website", "https://988lifeline.org/")  # official site :contentReference[oaicite:3]{index=3}

    with col2:
        if st.button("Show 911 Info", key="show_911"):
            st.warning("Emergency Services\nCall: 911\nUse only for emergencies.")

    with col3:
        if st.button("Show Campus Public Safety (optional)", key="show_ps"):
            st.info("Lawrenceville Public Safety\nPhone: (609) 896-0509")  # optional, from directory :contentReference[oaicite:4]{index=4}

    st.divider()

    st.subheader("Dining / Nutrition")
    st.write("Tsai Dining Menu:")
    st.link_button("Open Tsai Menu", "https://sites.google.com/lawrenceville.org/dining-menu/home")  # :contentReference[oaicite:5]{index=5}


# -------------------------
# Academic Help Resources
# -------------------------
with st.expander("Academic Help", expanded=(focus == "academic")):
    st.subheader("Peer Tutoring")
    st.write("Consults: every school day, 9:55–10:35")

    # Placeholder until you send the QR
    st.info("Peer Tutoring QR code: (upload coming next)")
    # When you send it, we’ll replace this with st.image(...) or a link_button

    st.divider()

    st.subheader("Quick Tips")
    st.write("• Reach out to your teacher for help!")
    st.write("• Ask a friend for help!")
    st.write("• See the peer tutors in the library!")
    st.write("• Ask your house’s academic representative!")


# -------------------------
# Dietary / Food Support
# -------------------------
with st.expander("Food & Dietary Support", expanded=(focus == "diet")):
    st.subheader("Food Support")
    st.write("If you’re feeling off because of food / energy / meals, start with:")
    st.write("• Checking the Tsai menu for options that work for you")
    st.write("• Logging what you ate (so you can notice patterns)")
    st.write("• Reaching out to the Health Center if you feel unwell")

    st.link_button("Open Tsai Menu", "https://sites.google.com/lawrenceville.org/dining-menu/home")  # :contentReference[oaicite:6]{index=6}


st.divider()
if st.button("Back to Homepage"):
    st.switch_page("newfile.py")