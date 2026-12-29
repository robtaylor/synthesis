// Memories, kept small and marked so that they aren't built from registers.
module memories (
    input  logic       clk, clk2, we, we2, re,
    input  logic [1:0] be,
    input  logic [2:0] a, b,
    input  logic signed [2:0] s,
    input  logic [7:0] d, e,
    output logic [7:0] read_first, write_first, no_change, async_read, bytes, bits_, two_writes, two_clocks,
    output logic [7:0] offset, reversed, signed_index, odd_size, falling, rom, rom_partial
);
    (* ram_style = "block" *) logic [7:0] m_rf[8], m_wf[8], m_nc[8], m_be[8], m_bit[8], m_2w[8], m_2c[8], m_neg[8];
    (* ram_style = "block" *) logic [7:0] m_off[4:11];
    (* ram_style = "block" *) logic [7:0] m_rev[7:0];
    (* ram_style = "block" *) logic [7:0] m_odd[5];
    (* ram_style = "block" *) logic [7:0] m_s[4];
    (* rom_style = "block" *) logic [7:0] m_rom[8];
    (* ram_style = "block" *) logic [7:0] m_init[0:7];

    always_ff @(posedge clk) begin
        if (we) m_rf[a] <= d;
        read_first <= m_rf[a];
    end
    always_ff @(posedge clk) begin
        if (we) m_wf[a] <= d;
        write_first <= we ? d : m_wf[a];
    end
    always_ff @(posedge clk)
        if (we) m_nc[a] <= d;
        else if (re) no_change <= m_nc[a];
    always_ff @(posedge clk) for (int i = 0; i < 2; i++) if (be[i]) m_be[a][4 * i +: 4] <= d[4 * i +: 4];
    assign async_read = m_rf[b];
    assign bytes = m_be[b];
    always_ff @(posedge clk) for (int i = 0; i < 8; i++) if (e[i]) m_bit[a][i] <= d[i];
    assign bits_ = m_bit[b];
    // The second write wins if both use one address.
    always_ff @(posedge clk) begin
        if (we) m_2w[a] <= d;
        if (we2) m_2w[b] <= e;
    end
    assign two_writes = m_2w[a];
    always_ff @(posedge clk) if (we) m_2c[a] <= d;
    always_ff @(posedge clk2) two_clocks <= m_2c[b];
    always_ff @(negedge clk) if (we) m_neg[a] <= d;
    assign falling = m_neg[b];

    always_ff @(posedge clk) if (we) m_off[{1'b0, a} + 4'd4] <= d;
    assign offset = m_off[{1'b0, b} + 4'd4];
    initial for (int i = 0; i < 8; i++) m_rev[i] = 8'(i * 3);
    always_ff @(posedge clk) if (we) m_rev[a] <= d;
    assign reversed = m_rev[b];
    // A negative index is outside the array, so these writes do nothing.
    always_ff @(posedge clk) if (we) m_s[s] <= d;
    assign signed_index = m_s[b[1:0]];
    always_ff @(posedge clk) if (we) m_odd[a] <= d;
    assign odd_size = b < 5 ? m_odd[b] : 0;
    initial for (int i = 0; i < 8; i++) m_rom[i] = 8'(i * i + 1);
    assign rom = m_rom[a];
    initial m_init = '{1, 2, 3, 4, 5, 6, 7, 8};
    always_ff @(posedge clk) if (we && re) m_init[a] <= d;
    assign rom_partial = m_init[b];
endmodule
